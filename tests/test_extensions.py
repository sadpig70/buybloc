"""Tests for strict parsing, refiner screening, pooled allocation, and stress testing."""

from __future__ import annotations

import io
import json
import random
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from buybloc.cli import main, sample_batch
from buybloc.engine import render_markdown, run, stress
from buybloc.models import (
    EPS,
    INVALID,
    POOLED,
    SECURED,
    SHORTED,
    TERMS_SET,
    FederationPolicy,
    Member,
    RefinerOffer,
)
from buybloc.registry import has_errors, parse_batch


def policy(**kw) -> FederationPolicy:
    return FederationPolicy(**kw)


def member(mid="m1", demand=1000.0, dues=True, redesign=0.0, resv=100.0) -> Member:
    return Member(mid, mid, demand, dues, redesign, resv)


def refiner(rid="r1", price=80.0, units=5000.0, compliant=True) -> RefinerOffer:
    return RefinerOffer(rid, rid, price, units, compliant)


def codes(issues) -> set[str]:
    return {i.code for i in issues}


def finding(result, mid):
    return next(f for f in result.findings if f.member_id == mid)


def base_member(**kw) -> dict:
    d = {"member_id": "m1", "demand_units": 100.0, "reservation_price": 100.0}
    d.update(kw)
    return d


def base_refiner(**kw) -> dict:
    d = {"refiner_id": "r1", "price_per_unit": 50.0, "available_units": 100.0, "terms_compliant": True}
    d.update(kw)
    return d


class TestStrictParsing(unittest.TestCase):
    def parse(self, members=None, refiners=None, **top):
        batch = {"members": members if members is not None else [base_member()],
                 "refiners": refiners if refiners is not None else [base_refiner()]}
        batch.update(top)
        return parse_batch(batch)

    def test_clean_batch_has_no_issues(self):
        _, ms, rs, issues = self.parse()
        self.assertEqual(issues, [])
        self.assertEqual(len(ms), 1)
        self.assertEqual(len(rs), 1)

    def test_sample_batch_parses_cleanly(self):
        self.assertEqual(parse_batch(sample_batch())[3], [])

    def test_unknown_member_field_blocks(self):
        issues = self.parse(members=[base_member(redesing_capacity=1.0)])[3]
        self.assertIn("unknown_field", codes(issues))

    def test_unknown_top_level_and_policy_fields_block(self):
        issues = self.parse(polcy={}, policy={"price_cieling": 5})[3]
        self.assertEqual([i.code for i in issues], ["unknown_field", "unknown_field"])

    def test_string_false_is_not_a_boolean(self):
        issues = self.parse(members=[base_member(dues_paid="false")],
                            refiners=[base_refiner(terms_compliant="false")])[3]
        self.assertEqual([i.code for i in issues], ["bad_type", "bad_type"])

    def test_boolean_is_not_a_number(self):
        issues = self.parse(members=[base_member(demand_units=True)])[3]
        self.assertIn("bad_type", codes(issues))

    def test_missing_refiner_price_blocks_instead_of_defaulting_to_zero(self):
        refs = [base_refiner()]
        del refs[0]["price_per_unit"]
        issues = self.parse(refiners=refs)[3]
        self.assertIn("missing_field", codes(issues))

    def test_missing_member_id_blocks(self):
        ms = [base_member()]
        del ms[0]["member_id"]
        self.assertIn("missing_field", codes(self.parse(members=ms)[3]))

    def test_non_object_records_block(self):
        _, _, _, issues = parse_batch({"members": [5], "refiners": "nope"})
        self.assertEqual(codes(issues), {"bad_type"})

    def test_non_finite_values_block(self):
        r = run(policy(), [member(demand=float("nan"))], [refiner(price=float("inf"))])
        self.assertEqual(r.posture.verdict, INVALID)
        self.assertEqual([i.code for i in r.issues], ["non_finite", "non_finite"])

    def test_parse_errors_do_not_add_no_members_noise(self):
        _, ms, rs, issues = self.parse(members=[base_member(bogus=1)])
        r = run(FederationPolicy(), ms, rs, issues)
        self.assertEqual(r.posture.verdict, INVALID)
        self.assertNotIn("no_members", codes(r.issues))

    def test_unknown_allocation_blocks(self):
        r = run(policy(allocation="magic"), [member()], [refiner()])
        self.assertIn("unknown_allocation", codes(r.issues))


class TestInvalidVerdict(unittest.TestCase):
    def test_invalid_is_distinct_from_coerced(self):
        r = run(policy(), [member(demand=-1.0)], [refiner()])
        self.assertEqual(r.posture.verdict, INVALID)
        self.assertTrue(has_errors(r.issues))

    def test_issues_are_in_run_json(self):
        r = run(policy(), [member(demand=-1.0)], [refiner()])
        self.assertEqual(r.summary_dict()["issues"][0]["code"], "negative_demand")


class TestGuaranteedFlag(unittest.TestCase):
    def test_guaranteed_follows_policy_when_dues_not_required(self):
        r = run(policy(guarantee_requires_dues=False), [member(dues=False)], [refiner()])
        self.assertTrue(r.findings[0].guaranteed)

    def test_guaranteed_requires_dues_by_default(self):
        r = run(policy(), [member(dues=False)], [refiner()])
        self.assertFalse(r.findings[0].guaranteed)


class TestRefinerScreening(unittest.TestCase):
    def test_every_refiner_has_a_screening_record(self):
        r = run(policy(price_ceiling=100.0), [member(demand=1000.0)],
                [refiner("ok", price=80.0), refiner("coercive", compliant=False),
                 refiner("gouger", price=130.0), refiner("both", price=130.0, compliant=False)])
        by_id = {s.refiner_id: s for s in r.screening}
        self.assertTrue(by_id["ok"].accepted)
        self.assertEqual(by_id["ok"].awarded_units, 1000.0)
        self.assertEqual(by_id["coercive"].reasons, ["non_compliant"])
        self.assertEqual(by_id["gouger"].reasons, ["above_ceiling"])
        self.assertEqual(by_id["both"].reasons, ["non_compliant", "above_ceiling"])
        self.assertEqual(by_id["both"].awarded_units, 0.0)

    def test_report_has_screening_section(self):
        r = run(policy(), [member()], [refiner("r|x")])
        md = render_markdown(r)
        self.assertIn("## Refiner Screening", md)
        self.assertIn("r\\|x", md)  # pipe escaped in table cells


class TestPooledAllocation(unittest.TestCase):
    def test_sample_pooled_secures_every_dues_member(self):
        b = sample_batch()
        b["policy"]["allocation"] = POOLED
        pol, ms, rs, issues = parse_batch(b)
        r = run(pol, ms, rs, issues)
        for mid in ("m-anchor", "m-mid", "m-small"):
            self.assertEqual(finding(r, mid).status, SECURED, mid)
        # anchor (reservation 95) is routed to the 92 refiner so cheaper supply reaches the 85/90 members
        anchor = {a.refiner_id: a.units for a in finding(r, "m-anchor").allocations}
        self.assertEqual(anchor, {"r-compliant-cheap": 1000.0, "r-compliant-mid": 3000.0})
        # the free-rider only gets what is left over
        self.assertEqual(finding(r, "m-freerider").status, SHORTED)

    def test_non_redesignable_demand_filled_first(self):
        # 1000 units, two members of 1000: one can redesign everything, one nothing.
        ms = [member("flex", redesign=1.0), member("rigid", redesign=0.0)]
        r = run(policy(allocation=POOLED), ms, [refiner(units=1000.0)])
        self.assertEqual(finding(r, "rigid").status, SECURED)
        self.assertEqual(r.posture.total_unmet, 0.0)
        self.assertEqual(r.posture.verdict, TERMS_SET)
        # greedy (largest/ID order) hands the supply to "flex" and coerces "rigid"
        g = run(policy(), ms, [refiner(units=1000.0)])
        self.assertEqual(finding(g, "rigid").status, SHORTED)

    def test_dues_never_sacrificed_for_free_rider(self):
        ms = [member("dues", dues=True), member("free", dues=False)]
        r = run(policy(allocation=POOLED), ms, [refiner(units=1000.0)])
        self.assertEqual(finding(r, "dues").status, SECURED)
        self.assertEqual(finding(r, "free").allocated_units, 0.0)

    def test_cheapest_supply_used_when_priority_ties(self):
        r = run(policy(allocation=POOLED), [member(demand=500.0)],
                [refiner("pricey", price=90.0), refiner("cheap", price=60.0)])
        self.assertEqual([a.refiner_id for a in r.findings[0].allocations], ["cheap"])

    def test_pooled_matches_or_beats_greedy_randomized(self):
        rng = random.Random(1234)
        for trial in range(300):
            ms = [Member(f"m{i}", "", float(rng.choice([0, 100, 250, 400, 800, 1500])), rng.random() < 0.7,
                         rng.choice([0.0, 0.1, 0.25, 0.5, 1.0]), float(rng.choice([70, 80, 85, 90, 95, 100])))
                  for i in range(rng.randint(1, 7))]
            rs = [RefinerOffer(f"r{j}", "", float(rng.choice([60, 75, 80, 88, 92, 99, 120])),
                               float(rng.choice([0, 200, 500, 1000, 3000])), rng.random() < 0.85)
                  for j in range(rng.randint(0, 5))]
            g = run(policy(), ms, rs)
            p = run(policy(allocation=POOLED), ms, rs)

            def unmet(res, guaranteed):
                return sum(f.unmet_units for f in res.findings if f.guaranteed == guaranteed)

            msg = f"trial {trial}"
            # Guaranteed members are never more coerced than under greedy.
            self.assertLessEqual(unmet(p, True), unmet(g, True) + 1e-6, msg)
            # Feasibility: capacity, reservation, demand, ceiling/compliance.
            cap = {r.refiner_id: r for r in rs}
            used: dict[str, float] = {}
            for f in p.findings:
                m = next(x for x in ms if x.member_id == f.member_id)
                self.assertLessEqual(f.allocated_units, m.demand_units + 1e-6, msg)
                for a in f.allocations:
                    r = cap[a.refiner_id]
                    self.assertTrue(r.terms_compliant and r.price_per_unit <= 100.0, msg)
                    self.assertLessEqual(a.price_per_unit, m.reservation_price, msg)
                    used[a.refiner_id] = used.get(a.refiner_id, 0.0) + a.units
            for rid, u in used.items():
                self.assertLessEqual(u, cap[rid].available_units + 1e-6, msg)
            self.assertGreaterEqual(p.posture.leverage_index + EPS, 0.0)

    def test_pooled_is_deterministic(self):
        b = sample_batch()
        pol, ms, rs, _ = parse_batch(b)
        pol = FederationPolicy(allocation=POOLED)
        self.assertEqual(run(pol, ms, rs).summary_dict(), run(pol, ms, rs).summary_dict())


class TestStress(unittest.TestCase):
    def test_flags_single_point_of_failure(self):
        rep = stress(policy(), [member(demand=1000.0)],
                     [refiner("only", units=1000.0)])
        self.assertEqual(rep["single_points_of_failure"], ["only"])
        self.assertFalse(rep["resilient"])

    def test_redundant_supply_is_resilient(self):
        rep = stress(policy(), [member(demand=1000.0)],
                     [refiner("a", units=1000.0), refiner("b", units=1000.0)])
        self.assertTrue(rep["resilient"])
        self.assertEqual(len(rep["scenarios"]), 2)

    def test_redesign_makes_bloc_resilient(self):
        rep = stress(policy(), [member(demand=1000.0, redesign=1.0)], [refiner("only")])
        self.assertTrue(rep["resilient"])
        self.assertEqual(rep["scenarios"][0]["verdict"], "held_by_substitution")

    def test_excluded_refiners_not_scenarios(self):
        rep = stress(policy(), [member()], [refiner("a"), refiner("bad", compliant=False)])
        self.assertEqual([s["removed_refiner"] for s in rep["scenarios"]], ["a"])


class TestCliExtensions(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def call(self, *argv, payload=None):
        path = self.dir / "batch.json"
        path.write_text(json.dumps(payload if payload is not None else sample_batch()), encoding="utf-8")
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            rc = main([argv[0], "--input", str(path), *argv[1:]])
        return rc, out.getvalue(), err.getvalue()

    def test_invalid_input_exits_two_with_reason_on_stderr(self):
        b = sample_batch()
        b["members"][0]["dues_paid"] = "false"
        rc, out, err = self.call("run", payload=b)
        self.assertEqual(rc, 2)
        self.assertIn("bad_type", err)
        self.assertEqual(json.loads(out)["posture"]["verdict"], INVALID)

    def test_allocation_flag_overrides_policy(self):
        rc, out, _ = self.call("run", "--allocation", "pooled")
        self.assertEqual(json.loads(out)["allocation"], "pooled")

    def test_stress_exit_codes(self):
        rc, out, _ = self.call("stress")
        self.assertEqual(rc, 1)  # sample bloc depends on both acceptable refiners
        self.assertEqual(json.loads(out)["single_points_of_failure"], ["r-compliant-cheap", "r-compliant-mid"])
        b = sample_batch()
        b["members"] = [{"member_id": "m", "demand_units": 100.0, "reservation_price": 100.0, "dues_paid": True}]
        rc, _, _ = self.call("stress", payload=b)
        self.assertEqual(rc, 0)

    def test_stress_invalid_exits_two(self):
        rc, _, _ = self.call("stress", payload={"members": [], "refiners": [], "oops": 1})
        self.assertEqual(rc, 2)


if __name__ == "__main__":
    unittest.main()
