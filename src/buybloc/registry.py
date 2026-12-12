"""BuyBloc input registry validation.

The registry vets the federation policy, each ``Member``, and each ``RefinerOffer``
before the engine aggregates or allocates anything. Validation is deterministic and never
raises on bad domain data — it returns a list of severity-coded issues so the CLI can
exit cleanly with evidence rather than a stack trace.

Two layers:

- ``parse_batch`` reads raw JSON strictly: unknown fields, wrong types (``"false"`` is not
  a boolean), missing ids, and missing prices are blocking issues. A missing price must
  never default to zero — a zero-priced refiner would win every unit.
- ``validate`` checks the typed records: ranges, finiteness, duplicates, and strategy.
"""

from __future__ import annotations

import math
from typing import Any

from .models import (
    ALLOCATION_STRATEGIES,
    FederationPolicy,
    Member,
    RefinerOffer,
    ValidationIssue,
)

BATCH_FIELDS = {"policy", "members", "refiners", "metadata"}

# field -> (kind, required). kind is "str" | "num" | "bool" | "dict".
POLICY_SCHEMA: dict[str, tuple[str, bool]] = {
    "price_ceiling": ("num", False),
    "require_terms_compliance": ("bool", False),
    "min_set_fill_rate": ("num", False),
    "guarantee_requires_dues": ("bool", False),
    "allocation": ("str", False),
}
MEMBER_SCHEMA: dict[str, tuple[str, bool]] = {
    "member_id": ("str", True),
    "name": ("str", False),
    "demand_units": ("num", True),
    "dues_paid": ("bool", False),
    "redesign_capacity": ("num", False),
    "reservation_price": ("num", True),
    "metadata": ("dict", False),
}
REFINER_SCHEMA: dict[str, tuple[str, bool]] = {
    "refiner_id": ("str", True),
    "name": ("str", False),
    "price_per_unit": ("num", True),
    "available_units": ("num", True),
    "terms_compliant": ("bool", False),
    "metadata": ("dict", False),
}


def _type_ok(kind: str, value: Any) -> bool:
    if kind == "num":
        # bool is a subclass of int in Python; reject it as a number.
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if kind == "bool":
        return isinstance(value, bool)
    if kind == "str":
        return isinstance(value, str)
    if kind == "dict":
        return isinstance(value, dict)
    return False


def _check_record(
    data: Any,
    schema: dict[str, tuple[str, bool]],
    where: str,
    ref_id: str | None,
) -> list[ValidationIssue]:
    if not isinstance(data, dict):
        return [ValidationIssue("bad_type", "error", f"{where} must be a JSON object", ref_id)]
    issues: list[ValidationIssue] = []
    for key in sorted(set(data) - set(schema)):
        issues.append(ValidationIssue("unknown_field", "error", f"{where}: unknown field '{key}'", ref_id))
    for key, (kind, required) in schema.items():
        if key not in data:
            if required:
                issues.append(ValidationIssue("missing_field", "error",
                                              f"{where}: required field '{key}' is missing", ref_id))
            continue
        if not _type_ok(kind, data[key]):
            issues.append(ValidationIssue("bad_type", "error",
                                          f"{where}: '{key}' must be {kind}, got {data[key]!r}", ref_id))
    return issues


def parse_batch(
    data: Any,
) -> tuple[FederationPolicy, list[Member], list[RefinerOffer], list[ValidationIssue]]:
    """Strictly parse a raw batch. Records with schema errors are reported and dropped."""
    issues: list[ValidationIssue] = []
    if not isinstance(data, dict):
        issues.append(ValidationIssue("bad_type", "error", "batch must be a JSON object", None))
        return FederationPolicy(), [], [], issues

    for key in sorted(set(data) - BATCH_FIELDS):
        issues.append(ValidationIssue("unknown_field", "error", f"batch: unknown field '{key}'", None))

    raw_policy = data.get("policy", {})
    policy_issues = _check_record(raw_policy, POLICY_SCHEMA, "policy", None)
    issues.extend(policy_issues)
    policy = FederationPolicy() if policy_issues else FederationPolicy.from_dict(raw_policy)

    members: list[Member] = []
    raw_members = data.get("members", [])
    if not isinstance(raw_members, list):
        issues.append(ValidationIssue("bad_type", "error", "'members' must be a list", None))
        raw_members = []
    for i, raw in enumerate(raw_members):
        ref = raw.get("member_id") if isinstance(raw, dict) and isinstance(raw.get("member_id"), str) else None
        rec_issues = _check_record(raw, MEMBER_SCHEMA, f"members[{i}]", ref)
        issues.extend(rec_issues)
        if not rec_issues:
            members.append(Member.from_dict(raw))

    refiners: list[RefinerOffer] = []
    raw_refiners = data.get("refiners", [])
    if not isinstance(raw_refiners, list):
        issues.append(ValidationIssue("bad_type", "error", "'refiners' must be a list", None))
        raw_refiners = []
    for i, raw in enumerate(raw_refiners):
        ref = raw.get("refiner_id") if isinstance(raw, dict) and isinstance(raw.get("refiner_id"), str) else None
        rec_issues = _check_record(raw, REFINER_SCHEMA, f"refiners[{i}]", ref)
        issues.extend(rec_issues)
        if not rec_issues:
            refiners.append(RefinerOffer.from_dict(raw))

    return policy, members, refiners, issues


def _non_finite(issues: list[ValidationIssue], ref_id: str | None, **fields: float) -> None:
    for name, value in fields.items():
        if not math.isfinite(value):
            issues.append(ValidationIssue("non_finite", "error", f"{name} {value} must be finite", ref_id))


def validate(
    policy: FederationPolicy,
    members: list[Member],
    refiners: list[RefinerOffer],
) -> list[ValidationIssue]:
    issues: list[ValidationIssue] = []

    # Policy.
    _non_finite(issues, None, price_ceiling=policy.price_ceiling, min_set_fill_rate=policy.min_set_fill_rate)
    if policy.price_ceiling < 0:
        issues.append(ValidationIssue("price_ceiling_negative", "error",
                                      f"price_ceiling {policy.price_ceiling} must be >= 0", None))
    if not 0.0 <= policy.min_set_fill_rate <= 1.0:
        issues.append(ValidationIssue("min_set_fill_rate_range", "error",
                                      f"min_set_fill_rate {policy.min_set_fill_rate} must be in [0, 1]", None))
    if policy.allocation not in ALLOCATION_STRATEGIES:
        issues.append(ValidationIssue("unknown_allocation", "error",
                                      f"allocation '{policy.allocation}' must be one of "
                                      f"{', '.join(ALLOCATION_STRATEGIES)}", None))

    if not members:
        issues.append(ValidationIssue("no_members", "error", "no members provided", None))

    seen: set[str] = set()
    for m in members:
        if not m.member_id:
            issues.append(ValidationIssue("empty_id", "error", "member_id must be non-empty", None))
        if m.member_id in seen:
            issues.append(ValidationIssue("duplicate_member", "error",
                                          f"duplicate member_id '{m.member_id}'", m.member_id))
        seen.add(m.member_id)
        _non_finite(issues, m.member_id, demand_units=m.demand_units,
                    redesign_capacity=m.redesign_capacity, reservation_price=m.reservation_price)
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
        if not r.refiner_id:
            issues.append(ValidationIssue("empty_id", "error", "refiner_id must be non-empty", None))
        if r.refiner_id in ref_seen:
            issues.append(ValidationIssue("duplicate_refiner", "error",
                                          f"duplicate refiner_id '{r.refiner_id}'", r.refiner_id))
        ref_seen.add(r.refiner_id)
        _non_finite(issues, r.refiner_id, price_per_unit=r.price_per_unit, available_units=r.available_units)
        if r.price_per_unit < 0:
            issues.append(ValidationIssue("negative_price", "error",
                                          f"price_per_unit {r.price_per_unit} must be >= 0", r.refiner_id))
        if r.available_units < 0:
            issues.append(ValidationIssue("negative_capacity", "error",
                                          f"available_units {r.available_units} must be >= 0", r.refiner_id))

    return issues


def has_errors(issues: list[ValidationIssue]) -> bool:
    return any(issue.severity == "error" for issue in issues)
