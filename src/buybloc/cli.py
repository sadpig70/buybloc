"""BuyBloc command line interface."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .engine import COERCED, render_markdown, run
from .models import FederationPolicy, Member, RefinerOffer


def load_batch(path: Path) -> tuple[FederationPolicy, list[Member], list[RefinerOffer]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    return (
        FederationPolicy.from_dict(data.get("policy", {})),
        [Member.from_dict(m) for m in data.get("members", [])],
        [RefinerOffer.from_dict(r) for r in data.get("refiners", [])],
    )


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
    policy, members, refiners = load_batch(Path(args.input))
    result = run(policy, members, refiners)
    print(json.dumps(result.summary_dict(), ensure_ascii=False, indent=2))
    return 1 if result.posture.verdict == COERCED else 0


def cmd_report(args: argparse.Namespace) -> int:
    policy, members, refiners = load_batch(Path(args.input))
    result = run(policy, members, refiners)
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(render_markdown(result), encoding="utf-8")
    print(f"wrote {output}")
    return 1 if result.posture.verdict == COERCED else 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="buybloc")
    sub = parser.add_subparsers(dest="command", required=True)

    sample = sub.add_parser("sample", help="write a sample member + refiner batch + policy JSON")
    sample.add_argument("--output", required=True)
    sample.set_defaults(func=cmd_sample)

    r = sub.add_parser("run", help="aggregate, set terms, allocate, substitute; print posture (JSON)")
    r.add_argument("--input", required=True)
    r.set_defaults(func=cmd_run)

    report = sub.add_parser("report", help="write a markdown federation report")
    report.add_argument("--input", required=True)
    report.add_argument("--output", required=True)
    report.set_defaults(func=cmd_report)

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
