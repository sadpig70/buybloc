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

from dataclasses import dataclass

from .models import (
    COERCED,
    EPS,
    HELD_BY_SUBSTITUTION,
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

    def summary_dict(self) -> dict:
        return {
            "posture": self.posture.to_dict(),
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


def allocate_member(
    accepted: list[RefinerOffer],
    member: Member,
    remaining: dict[str, float],
) -> MemberFinding:
    """Fill one member from acceptable refiners cheapest-first, then redesign escape."""
    guaranteed = member.dues_paid
    allocations: list[Allocation] = []
    allocated = 0.0
    saw_acceptable = False
    saw_within_reservation = False
    for r in accepted:
        saw_acceptable = True
        if r.price_per_unit > member.reservation_price:
            continue
        saw_within_reservation = True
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
        if not saw_acceptable:
            reasons.append("no_acceptable_refiner")
        elif not saw_within_reservation:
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


def run(policy: FederationPolicy, members: list[Member], refiners: list[RefinerOffer]) -> FederationResult:
    """Run aggregate -> set terms -> allocate -> substitute over the federation."""
    issues = validate(policy, members, refiners)
    if has_errors(issues):
        posture = FederationPosture(COERCED, len(members), len(refiners), 0, 0, 0, 0,
                                    0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0)
        return FederationResult(posture, [], [], issues)

    accepted = acceptable_refiners(policy, refiners)
    remaining = {r.refiner_id: r.available_units for r in accepted}

    # L9: dues-paying (guaranteed) members are served first when the policy requires dues.
    def order_key(m: Member) -> tuple:
        dues_first = 0 if (m.dues_paid or not policy.guarantee_requires_dues) else 1
        return (dues_first, -m.demand_units, m.member_id)

    ordered = sorted(members, key=order_key)

    findings_by_id: dict[str, MemberFinding] = {}
    evidence: list[EvidenceItem] = []
    for m in ordered:
        f = allocate_member(accepted, m, remaining)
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
    return FederationResult(posture, findings, evidence, issues)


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
    lines.append(f"- **Verdict: {p.verdict.upper()}**")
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

    lines.append("")
    lines.append("## Member Allocations")
    lines.append("")
    if result.findings:
        lines.append("| Member | Status | Demand | Allocated | Substituted | Unmet | Cost | Dues | Reasons |")
        lines.append("|---|---|---|---|---|---|---|---|---|")
        for f in result.findings:
            reasons = ", ".join(f.reasons) if f.reasons else "-"
            lines.append(
                f"| {f.member_id} | {f.status} | {f.demand_units:g} | {f.allocated_units:g} | "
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
