"""BuyBloc demand-federation engine: aggregate -> set terms -> allocate -> substitute.

The one engine behind a demand-side buying cartel. The DemandFederation pools member
demand into a guaranteed (dues) pool and a residual (non-dues) pool (`L9`). The TermSetter
keeps only refiners that meet the bloc's reservation terms — governance-compliant and at
or below the price ceiling — so a coercive refiner wins no volume (`L1`). The Allocator
fills guaranteed members first from the cheapest acceptable refiner, deducting finite
capacity. The SubstitutionEscape covers any shortfall with magnet-free redesign capacity
(`L17`); whatever neither an acceptable refiner nor redesign can meet is the coerced
residual.

Everything here is exact gate logic, a fixed allocation order, greedy cheapest-first
allocation, and exact arithmetic. No value is judged at run time, and every member is
recorded in `evidence`.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass

from .models import (
    COERCED,
    EPS,
    HELD_BY_SUBSTITUTION,
    INVALID,
    POOLED,
    SECURED,
    SHORTED,
    SUBSTITUTED,
    TERMS_SET,
    Allocation,
    EvidenceItem,
    FederationPolicy,
    FederationPosture,
    Member,
    MemberFinding,
    RefinerOffer,
    RefinerScreening,
    ValidationIssue,
    clamp01,
)
from .registry import has_errors, validate

DISCLAIMER = (
    "Allocation plan only. BuyBloc aggregates member demand, screens refiner offers against "
    "the federation's declared reservation terms, allocates finite supply to members, and "
    "covers shortfalls with declared redesign capacity; it is not a binding supply contract, "
    "a price-fixing agreement, an antitrust clearance, or a settlement of funds, and it does "
    "not reserve supply or move money."
)


@dataclass(frozen=True)
class FederationResult:
    posture: FederationPosture
    findings: list[MemberFinding]
    evidence: list[EvidenceItem]
    issues: list[ValidationIssue]
    screening: list[RefinerScreening]
    allocation: str = "greedy"

    def summary_dict(self) -> dict:
        return {
            "posture": self.posture.to_dict(),
            "allocation": self.allocation,
            "issues": [i.to_dict() for i in self.issues],
            "refiner_screening": [s.to_dict() for s in self.screening],
            "findings": [f.to_dict() for f in self.findings],
            "evidence": [e.to_dict() for e in self.evidence],
            "disclaimer": DISCLAIMER,
        }


def acceptable_refiners(policy: FederationPolicy, refiners: list[RefinerOffer]) -> list[RefinerOffer]:
    """Refiners that meet the bloc's reservation terms — buyers set the terms (L1)."""
    out: list[RefinerOffer] = []
    for r in refiners:
        if policy.require_terms_compliance and not r.terms_compliant:
            continue
        if r.price_per_unit > policy.price_ceiling:
            continue
        out.append(r)
    # Cheapest acceptable supply first; tie-broken by refiner_id.
    out.sort(key=lambda r: (r.price_per_unit, r.refiner_id))
    return out


def screen_refiners(
    policy: FederationPolicy,
    refiners: list[RefinerOffer],
    findings: list[MemberFinding],
) -> list[RefinerScreening]:
    """Evidence for every term decision (R2): why each refiner was admitted or excluded."""
    awarded: dict[str, float] = {}
    for f in findings:
        for a in f.allocations:
            awarded[a.refiner_id] = awarded.get(a.refiner_id, 0.0) + a.units
    out: list[RefinerScreening] = []
    for r in refiners:
        reasons: list[str] = []
        if policy.require_terms_compliance and not r.terms_compliant:
            reasons.append("non_compliant")
        if r.price_per_unit > policy.price_ceiling:
            reasons.append("above_ceiling")
        out.append(RefinerScreening(r.refiner_id, not reasons, reasons, awarded.get(r.refiner_id, 0.0)))
    return out


def is_guaranteed(policy: FederationPolicy, member: Member) -> bool:
    """Whether a member is in the guaranteed (first-served) pool (L9)."""
    return member.dues_paid or not policy.guarantee_requires_dues


def allocate_member(
    accepted: list[RefinerOffer],
    member: Member,
    remaining: dict[str, float],
    guaranteed: bool | None = None,
) -> MemberFinding:
    """Fill one member from acceptable refiners cheapest-first, then redesign escape."""
    allocations: list[Allocation] = []
    allocated = 0.0
    for r in accepted:
        if r.price_per_unit > member.reservation_price:
            continue
        if allocated >= member.demand_units - EPS:
            break
        avail = remaining.get(r.refiner_id, 0.0)
        if avail <= EPS:
            continue
        take = min(avail, member.demand_units - allocated)
        if take <= EPS:
            continue
        allocations.append(Allocation(r.refiner_id, take, r.price_per_unit))
        remaining[r.refiner_id] -= take
        allocated += take
    return finish_member(accepted, member, allocations,
                         member.dues_paid if guaranteed is None else guaranteed)


def finish_member(
    accepted: list[RefinerOffer],
    member: Member,
    allocations: list[Allocation],
    guaranteed: bool,
) -> MemberFinding:
    """Apply the redesign escape (L17) to a member's refiner allocations and classify it."""
    allocated = sum(a.units for a in allocations)
    cost = sum(a.cost for a in allocations)
    shortfall = max(0.0, member.demand_units - allocated)
    # L17: redesign capacity covers up to redesign_capacity * demand of the shortfall.
    substitutable = clamp01(member.redesign_capacity) * member.demand_units
    substituted = min(shortfall, substitutable)
    unmet = shortfall - substituted

    if allocated >= member.demand_units - EPS:
        status = SECURED
        reasons: list[str] = []
    elif unmet <= EPS:
        status = SUBSTITUTED
        reasons = ["redesign_substituted"]
    else:
        status = SHORTED
        reasons = []
        if substituted > EPS:
            reasons.append("redesign_partial")
        if not accepted:
            reasons.append("no_acceptable_refiner")
        elif not any(r.price_per_unit <= member.reservation_price for r in accepted):
            reasons.append("above_reservation")
        else:
            reasons.append("insufficient_capacity")

    return MemberFinding(
        member_id=member.member_id,
        status=status,
        demand_units=member.demand_units,
        allocated_units=allocated,
        substituted_units=substituted,
        unmet_units=unmet,
        cost=cost,
        guaranteed=guaranteed,
        allocations=allocations,
        reasons=reasons,
    )


def _min_cost_flow(n: int, arcs: list[tuple[int, int, float, float]], s: int, t: int) -> list[float]:
    """Min-cost flow by successive shortest paths (SPFA). Returns flow on each input arc.

    Augments while a negative-cost s->t path exists, so the result is the minimum-cost
    flow (not necessarily maximum). Callers encode priorities as negative arc costs.
    """
    # Residual graph: edge i and its reverse i^1.
    to: list[int] = []
    cap: list[float] = []
    cost: list[float] = []
    adj: list[list[int]] = [[] for _ in range(n)]
    for u, v, c, w in arcs:
        adj[u].append(len(to)); to.append(v); cap.append(c); cost.append(w)
        adj[v].append(len(to)); to.append(u); cap.append(0.0); cost.append(-w)

    while True:
        dist = [float("inf")] * n
        prev_edge = [-1] * n
        in_queue = [False] * n
        dist[s] = 0.0
        queue = deque([s])
        in_queue[s] = True
        while queue:
            u = queue.popleft()
            in_queue[u] = False
            du = dist[u]
            for e in adj[u]:
                if cap[e] > EPS:
                    v = to[e]
                    nd = du + cost[e]
                    if nd < dist[v] - EPS:
                        dist[v] = nd
                        prev_edge[v] = e
                        if not in_queue[v]:
                            queue.append(v)
                            in_queue[v] = True
        if dist[t] == float("inf") or dist[t] >= -EPS:
            break
        push = float("inf")
        v = t
        while v != s:
            e = prev_edge[v]
            push = min(push, cap[e])
            v = to[e ^ 1]
        v = t
        while v != s:
            e = prev_edge[v]
            cap[e] -= push
            cap[e ^ 1] += push
            v = to[e ^ 1]

    return [cap[2 * i + 1] for i in range(len(arcs))]  # reverse residual == flow


def allocate_pooled(
    policy: FederationPolicy,
    accepted: list[RefinerOffer],
    members: list[Member],
) -> dict[str, list[Allocation]]:
    """Solve the whole pool at once instead of member-by-member (L9 pooling).

    Lexicographic objective, encoded as per-unit arc weights:
      1. least unmet demand among guaranteed members,
      2. most refiner supply to guaranteed members (secured over substituted),
      3. least unmet demand among residual (non-guaranteed) members,
      4. most refiner supply to residual members,
      5. lowest total cost.
    A member's demand is split into a "hard" tier (the part redesign cannot cover) and a
    "soft" tier (the part it can); filling the hard tier is what avoids coercion.

    Scale: a member's options depend only on whether it is guaranteed and which acceptable
    refiners fit its reservation price — a prefix of the price-sorted list. Members are
    collapsed into at most 2 * (refiners + 1) groups, the flow is solved on groups, and
    each group's result is split pro-rata across its members. Every member in a group
    faces identical prices, so the split changes no objective.
    """
    max_price = max((r.price_per_unit for r in accepted), default=0.0)
    big = max_price + 1.0  # per-unit priority gap must exceed any price difference
    weights = {  # (guaranteed, hard_tier) -> per-unit priority reward
        (True, True): 4 * big, (True, False): 3 * big,
        (False, True): 2 * big, (False, False): 1 * big,
    }

    def tiers(m: Member) -> tuple[float, float]:
        soft = clamp01(m.redesign_capacity) * m.demand_units
        return m.demand_units - soft, soft

    # accepted is sorted by price, so the affordable set is accepted[:k].
    groups: dict[tuple[bool, int], list[Member]] = {}
    for m in members:
        if m.demand_units <= EPS:
            continue
        k = sum(1 for r in accepted if r.price_per_unit <= m.reservation_price)
        if k:
            groups.setdefault((is_guaranteed(policy, m), k), []).append(m)
    keys = sorted(groups, key=lambda g: (not g[0], g[1]))

    s, t = 0, 1
    r_node = {r.refiner_id: 2 + i for i, r in enumerate(accepted)}
    g_node = {g: 2 + len(accepted) + i for i, g in enumerate(keys)}
    n = 2 + len(accepted) + len(keys)

    arcs: list[tuple[int, int, float, float]] = []
    supply_arcs: dict[tuple[bool, int], list[tuple[int, RefinerOffer]]] = {g: [] for g in keys}
    tier_arcs: dict[tuple[bool, int], list[int | None]] = {}
    for r in accepted:
        arcs.append((s, r_node[r.refiner_id], r.available_units, 0.0))
    for g in keys:
        guaranteed, k = g
        hard = sum(tiers(m)[0] for m in groups[g])
        soft = sum(tiers(m)[1] for m in groups[g])
        for r in accepted[:k]:
            supply_arcs[g].append((len(arcs), r))
            arcs.append((r_node[r.refiner_id], g_node[g], hard + soft, r.price_per_unit))
        idx: list[int | None] = []
        for cap_, is_hard in ((hard, True), (soft, False)):
            if cap_ > EPS:
                idx.append(len(arcs))
                arcs.append((g_node[g], t, cap_, -weights[(guaranteed, is_hard)]))
            else:
                idx.append(None)
        tier_arcs[g] = idx

    flows = _min_cost_flow(n, arcs, s, t)

    out: dict[str, list[Allocation]] = {m.member_id: [] for m in members}
    for g in keys:
        ms = groups[g]
        hard_idx, soft_idx = tier_arcs[g]
        hard_flow = flows[hard_idx] if hard_idx is not None else 0.0
        soft_flow = flows[soft_idx] if soft_idx is not None else 0.0
        hard_total = sum(tiers(m)[0] for m in ms)
        soft_total = sum(tiers(m)[1] for m in ms)
        targets: dict[str, float] = {}
        for m in ms:
            h, sft = tiers(m)
            targets[m.member_id] = (hard_flow * h / hard_total if hard_total > EPS else 0.0) + \
                                   (soft_flow * sft / soft_total if soft_total > EPS else 0.0)
        total_target = sum(targets.values())
        if total_target <= EPS:
            continue
        for arc_idx, r in supply_arcs[g]:
            f = flows[arc_idx]
            if f <= EPS:
                continue
            for m in ms:
                units = f * targets[m.member_id] / total_target
                if units > EPS:
                    out[m.member_id].append(Allocation(r.refiner_id, units, r.price_per_unit))
    for allocs in out.values():
        allocs.sort(key=lambda a: (a.price_per_unit, a.refiner_id))
    return out


def run(
    policy: FederationPolicy,
    members: list[Member],
    refiners: list[RefinerOffer],
    pre_issues: list[ValidationIssue] | None = None,
) -> FederationResult:
    """Run aggregate -> set terms -> allocate -> substitute over the federation.

    ``pre_issues`` carries issues found while parsing raw input (see ``parse_batch``).
    """
    pre = list(pre_issues or [])
    checked = validate(policy, members, refiners)
    if has_errors(pre):
        # Records rejected while parsing were dropped; "no members" would just be noise.
        checked = [i for i in checked if i.code != "no_members"]
    issues = pre + checked
    if has_errors(issues):
        posture = FederationPosture(INVALID, len(members), len(refiners), 0, 0, 0, 0,
                                    0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0)
        return FederationResult(posture, [], [], issues, [], policy.allocation)

    accepted = acceptable_refiners(policy, refiners)

    # L9: guaranteed (dues-paying) members are served first when the policy requires dues.
    def order_key(m: Member) -> tuple:
        return (0 if is_guaranteed(policy, m) else 1, -m.demand_units, m.member_id)

    ordered = sorted(members, key=order_key)

    if policy.allocation == POOLED:
        pooled = allocate_pooled(policy, accepted, members)
        allocate = lambda m: finish_member(accepted, m, pooled[m.member_id], is_guaranteed(policy, m))  # noqa: E731
    else:
        remaining = {r.refiner_id: r.available_units for r in accepted}
        allocate = lambda m: allocate_member(accepted, m, remaining, is_guaranteed(policy, m))  # noqa: E731

    findings_by_id: dict[str, MemberFinding] = {}
    evidence: list[EvidenceItem] = []
    for m in ordered:
        f = allocate(m)
        findings_by_id[m.member_id] = f
        alloc_desc = ", ".join(f"{a.refiner_id}:{a.units:g}@{a.price_per_unit:g}" for a in f.allocations) or "-"
        evidence.append(
            EvidenceItem(
                m.member_id,
                f"demand {m.demand_units:g} dues {m.dues_paid} resv {m.reservation_price:g} "
                f"redesign {m.redesign_capacity:g} -> {f.status}; allocated {f.allocated_units:g} "
                f"substituted {f.substituted_units:g} unmet {f.unmet_units:g} "
                f"cost {f.cost:.4g} allocs [{alloc_desc}]"
                + (f" [{', '.join(f.reasons)}]" if f.reasons else ""),
                "declared member book + refiner book + federation policy",
            )
        )

    # Report findings in the original member input order for stable output.
    findings = [findings_by_id[m.member_id] for m in members]
    posture = _aggregate(policy, len(refiners), accepted, findings)
    screening = screen_refiners(policy, refiners, findings)
    return FederationResult(posture, findings, evidence, issues, screening, policy.allocation)


def stress(policy: FederationPolicy, members: list[Member], refiners: list[RefinerOffer]) -> dict:
    """Does the bloc hold its leverage if any one acceptable refiner walks away?

    Re-runs the federation once per acceptable refiner with that refiner removed and
    reports the verdict and leverage change. A refiner whose exit flips the verdict to
    ``coerced`` is a single point of failure — exactly the dependence the bloc exists to
    remove.
    """
    baseline = run(policy, members, refiners)
    if baseline.posture.verdict == INVALID:
        return {"baseline": baseline.posture.to_dict(), "scenarios": [],
                "issues": [i.to_dict() for i in baseline.issues]}
    base_p = baseline.posture
    scenarios = []
    for r in acceptable_refiners(policy, refiners):
        p = run(policy, members, [x for x in refiners if x.refiner_id != r.refiner_id]).posture
        scenarios.append({
            "removed_refiner": r.refiner_id,
            "verdict": p.verdict,
            "leverage_index": round(p.leverage_index, 6),
            "leverage_drop": round(base_p.leverage_index - p.leverage_index, 6),
            "total_unmet": round(p.total_unmet, 4),
            "total_substituted": round(p.total_substituted, 4),
            "single_point_of_failure": base_p.verdict != COERCED and p.verdict == COERCED,
        })
    scenarios.sort(key=lambda x: (-x["leverage_drop"], x["removed_refiner"]))
    spofs = [x["removed_refiner"] for x in scenarios if x["single_point_of_failure"]]
    return {
        "allocation": policy.allocation,
        "baseline": base_p.to_dict(),
        "resilient": not spofs and base_p.verdict != COERCED,
        "single_points_of_failure": spofs,
        "scenarios": scenarios,
    }


def _aggregate(
    policy: FederationPolicy,
    refiner_count: int,
    accepted: list[RefinerOffer],
    findings: list[MemberFinding],
) -> FederationPosture:
    secured = [f for f in findings if f.status == SECURED]
    substituted = [f for f in findings if f.status == SUBSTITUTED]
    shorted = [f for f in findings if f.status == SHORTED]

    total_demand = sum(f.demand_units for f in findings)
    total_allocated = sum(f.allocated_units for f in findings)
    total_substituted = sum(f.substituted_units for f in findings)
    total_unmet = sum(f.unmet_units for f in findings)
    total_cost = sum(f.cost for f in findings)
    avg_price = (total_cost / total_allocated) if total_allocated > EPS else 0.0

    on_terms = total_allocated + total_substituted
    leverage_index = (on_terms / total_demand) if total_demand > EPS else 1.0

    if leverage_index >= policy.min_set_fill_rate and total_allocated > EPS:
        verdict = TERMS_SET
    elif leverage_index >= policy.min_set_fill_rate:
        verdict = HELD_BY_SUBSTITUTION
    else:
        verdict = COERCED

    return FederationPosture(
        verdict=verdict,
        member_count=len(findings),
        refiner_count=refiner_count,
        acceptable_refiner_count=len(accepted),
        secured_count=len(secured),
        substituted_count=len(substituted),
        shorted_count=len(shorted),
        total_demand=total_demand,
        total_allocated=total_allocated,
        total_substituted=total_substituted,
        total_unmet=total_unmet,
        leverage_index=leverage_index,
        total_cost=total_cost,
        avg_price_per_unit=avg_price,
    )


def render_markdown(result: FederationResult) -> str:
    p = result.posture
    lines: list[str] = []
    lines.append("# BuyBloc Federation Report")
    lines.append("")
    lines.append(f"- **Verdict: {p.verdict.upper()}** (allocation: {result.allocation})")
    lines.append(
        f"- Members: {p.member_count} | secured: {p.secured_count} | substituted: {p.substituted_count} | "
        f"shorted: {p.shorted_count}"
    )
    lines.append(
        f"- Refiners: {p.refiner_count} | acceptable on bloc terms: {p.acceptable_refiner_count}"
    )
    lines.append(
        f"- Demand met on bloc terms: allocated {p.total_allocated:g} + substituted {p.total_substituted:g} "
        f"/ demand {p.total_demand:g} (**leverage {p.leverage_index:.3g}**) | unmet {p.total_unmet:g}"
    )
    lines.append(
        f"- Cost: {p.total_cost:g} | avg price/unit: {p.avg_price_per_unit:.4g}"
    )

    if result.issues:
        lines.append("")
        lines.append("## Blocking Issues")
        lines.append("")
        for issue in result.issues:
            scope = f" ({issue.ref_id})" if issue.ref_id else ""
            lines.append(f"- **[{issue.severity}] {issue.code}**{scope} — {issue.message}")

    if result.screening:
        lines.append("")
        lines.append("## Refiner Screening")
        lines.append("")
        lines.append("| Refiner | On bloc terms | Reasons | Units awarded |")
        lines.append("|---|---|---|---|")
        for sc in result.screening:
            reasons = ", ".join(sc.reasons) if sc.reasons else "-"
            lines.append(f"| {_md(sc.refiner_id)} | {sc.accepted} | {reasons} | {sc.awarded_units:g} |")

    lines.append("")
    lines.append("## Member Allocations")
    lines.append("")
    if result.findings:
        lines.append("| Member | Status | Demand | Allocated | Substituted | Unmet | Cost | Dues | Reasons |")
        lines.append("|---|---|---|---|---|---|---|---|---|")
        for f in result.findings:
            reasons = ", ".join(f.reasons) if f.reasons else "-"
            lines.append(
                f"| {_md(f.member_id)} | {f.status} | {f.demand_units:g} | {f.allocated_units:g} | "
                f"{f.substituted_units:g} | {f.unmet_units:g} | {f.cost:.4g} | {f.guaranteed} | {reasons} |"
            )
    else:
        lines.append("- No members allocated.")

    lines.append("")
    lines.append("## Evidence Trail")
    lines.append("")
    for e in result.evidence:
        lines.append(f"- `{e.member_id}` — {e.detail}")

    lines.append("")
    lines.append("---")
    lines.append("")
    lines.append(f"> {DISCLAIMER}")
    lines.append("")
    return "\n".join(lines)


def _md(text: str) -> str:
    """Escape a value for a markdown table cell."""
    return text.replace("|", "\\|")
