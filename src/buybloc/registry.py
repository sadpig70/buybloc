"""BuyBloc input registry validation.

The registry vets the federation policy, each ``Member``, and each ``RefinerOffer``
before the engine aggregates or allocates anything. Validation is deterministic and never
raises on bad domain data — it returns a list of severity-coded issues so the CLI can
exit cleanly with evidence rather than a stack trace.
"""

from __future__ import annotations

from .models import FederationPolicy, Member, RefinerOffer, ValidationIssue


def validate(
    policy: FederationPolicy,
    members: list[Member],
    refiners: list[RefinerOffer],
) -> list[ValidationIssue]:
    issues: list[ValidationIssue] = []

    # Policy.
    if policy.price_ceiling < 0:
        issues.append(ValidationIssue("price_ceiling_negative", "error",
                                      f"price_ceiling {policy.price_ceiling} must be >= 0", None))
    if not 0.0 <= policy.min_set_fill_rate <= 1.0:
        issues.append(ValidationIssue("min_set_fill_rate_range", "error",
                                      f"min_set_fill_rate {policy.min_set_fill_rate} must be in [0, 1]", None))

    if not members:
        issues.append(ValidationIssue("no_members", "error", "no members provided", None))

    seen: set[str] = set()
    for m in members:
        if m.member_id in seen:
            issues.append(ValidationIssue("duplicate_member", "error",
                                          f"duplicate member_id '{m.member_id}'", m.member_id))
        seen.add(m.member_id)
        if m.demand_units < 0:
            issues.append(ValidationIssue("negative_demand", "error",
                                          f"demand_units {m.demand_units} must be >= 0", m.member_id))
        if not 0.0 <= m.redesign_capacity <= 1.0:
            issues.append(ValidationIssue("redesign_capacity_range", "error",
                                          f"redesign_capacity {m.redesign_capacity} must be in [0, 1]", m.member_id))
        if m.reservation_price < 0:
            issues.append(ValidationIssue("negative_reservation_price", "error",
                                          f"reservation_price {m.reservation_price} must be >= 0", m.member_id))

    ref_seen: set[str] = set()
    for r in refiners:
        if r.refiner_id in ref_seen:
            issues.append(ValidationIssue("duplicate_refiner", "error",
                                          f"duplicate refiner_id '{r.refiner_id}'", r.refiner_id))
        ref_seen.add(r.refiner_id)
        if r.price_per_unit < 0:
            issues.append(ValidationIssue("negative_price", "error",
                                          f"price_per_unit {r.price_per_unit} must be >= 0", r.refiner_id))
        if r.available_units < 0:
            issues.append(ValidationIssue("negative_capacity", "error",
                                          f"available_units {r.available_units} must be >= 0", r.refiner_id))

    return issues


def has_errors(issues: list[ValidationIssue]) -> bool:
    return any(issue.severity == "error" for issue in issues)
