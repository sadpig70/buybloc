"""BuyBloc command line interface."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .engine import FederationResult, render_markdown, run, stress
from .models import ALLOCATION_STRATEGIES, COERCED, INVALID, FederationPolicy, Member, RefinerOffer, ValidationIssue
from .registry import parse_batch


def load_batch(
    path: Path,
) -> tuple[FederationPolicy, list[Member], list[RefinerOffer], list[ValidationIssue]]:
    """Read and strictly parse a batch file; schema problems come back as issues."""
    return parse_batch(json.loads(path.read_text(encoding="utf-8")))


def _exit_code(result: FederationResult) -> int:
    """0 = bloc holds, 1 = coerced, 2 = invalid input."""
    if result.posture.verdict == INVALID:
        return 2
    return 1 if result.posture.verdict == COERCED else 0


def _apply_overrides(policy: FederationPolicy, args: argparse.Namespace) -> FederationPolicy:
    if getattr(args, "allocation", None):
        return FederationPolicy(policy.price_ceiling, policy.require_terms_compliance,
                                policy.min_set_fill_rate, policy.guarantee_requires_dues,
                                args.allocation)
    return policy


def _load_and_run(args: argparse.Namespace) -> FederationResult:
    policy, members, refiners, issues = load_batch(Path(args.input))
    result = run(_apply_overrides(policy, args), members, refiners, issues)
    if result.posture.verdict == INVALID:
        for issue in result.issues:
            scope = f" ({issue.ref_id})" if issue.ref_id else ""
            print(f"buybloc: [{issue.severity}] {issue.code}{scope}: {issue.message}", file=sys.stderr)
    return result


def sample_batch() -> dict:
    return {
        "policy": {
            "price_ceiling": 100.0, "require_terms_compliance": True,
            "min_set_fill_rate": 0.9, "guarantee_requires_dues": True,
        },
        "members": [
            {"member_id": "m-anchor", "name": "Anchor OEM (dues)", "demand_units": 4000.0,
             "dues_paid": True, "redesign_capacity": 0.2, "reservation_price": 95.0},
            {"member_id": "m-mid", "name": "Mid-tier OEM (dues)", "demand_units": 3000.0,
             "dues_paid": True, "redesign_capacity": 0.5, "reservation_price": 90.0},
            {"member_id": "m-small", "name": "Small OEM (dues)", "demand_units": 2000.0,
             "dues_paid": True, "redesign_capacity": 1.0, "reservation_price": 85.0},
            {"member_id": "m-freerider", "name": "Non-dues OEM (residual only)", "demand_units": 2500.0,
             "dues_paid": False, "redesign_capacity": 0.1, "reservation_price": 100.0},
        ],
        "refiners": [
            {"refiner_id": "r-compliant-cheap", "name": "Compliant low-cost refiner",
             "price_per_unit": 80.0, "available_units": 6000.0, "terms_compliant": True},
            {"refiner_id": "r-compliant-mid", "name": "Compliant mid-cost refiner",
             "price_per_unit": 92.0, "available_units": 4000.0, "terms_compliant": True},
            {"refiner_id": "r-coercive", "name": "Non-compliant coercive refiner",
             "price_per_unit": 70.0, "available_units": 9000.0, "terms_compliant": False},
            {"refiner_id": "r-gouger", "name": "Compliant but above ceiling",
             "price_per_unit": 130.0, "available_units": 5000.0, "terms_compliant": True},
        ],
        "metadata": {"schema_version": "buybloc.batch.v0.1"},
    }


def cmd_sample(args: argparse.Namespace) -> int:
    path = Path(args.output)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(sample_batch(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {path}")
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    result = _load_and_run(args)
    print(json.dumps(result.summary_dict(), ensure_ascii=False, indent=2))
    return _exit_code(result)


def cmd_report(args: argparse.Namespace) -> int:
    result = _load_and_run(args)
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(render_markdown(result), encoding="utf-8")
    print(f"wrote {output}")
    return _exit_code(result)


def cmd_stress(args: argparse.Namespace) -> int:
    policy, members, refiners, issues = load_batch(Path(args.input))
    policy = _apply_overrides(policy, args)
    if issues:
        result = run(policy, members, refiners, issues)
        print(json.dumps({"baseline": result.posture.to_dict(),
                          "issues": [i.to_dict() for i in result.issues]}, indent=2))
        return 2
    report = stress(policy, members, refiners)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if report["baseline"]["verdict"] == INVALID:
        return 2
    return 0 if report["resilient"] else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="buybloc")
    sub = parser.add_subparsers(dest="command", required=True)

    sample = sub.add_parser("sample", help="write a sample member + refiner batch + policy JSON")
    sample.add_argument("--output", required=True)
    sample.set_defaults(func=cmd_sample)

    def add_allocation(p: argparse.ArgumentParser) -> None:
        p.add_argument("--allocation", choices=list(ALLOCATION_STRATEGIES),
                       help="override the policy's allocation strategy")

    r = sub.add_parser("run", help="aggregate, set terms, allocate, substitute; print posture (JSON)")
    r.add_argument("--input", required=True)
    add_allocation(r)
    r.set_defaults(func=cmd_run)

    report = sub.add_parser("report", help="write a markdown federation report")
    report.add_argument("--input", required=True)
    report.add_argument("--output", required=True)
    add_allocation(report)
    report.set_defaults(func=cmd_report)

    st = sub.add_parser("stress", help="re-run with each acceptable refiner removed; flag single points of failure")
    st.add_argument("--input", required=True)
    add_allocation(st)
    st.set_defaults(func=cmd_stress)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except Exception as exc:  # noqa: BLE001 - concise CLI failure.
        print(f"buybloc error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
