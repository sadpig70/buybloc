"""Tests for the BuyBloc demand-federation engine."""

from __future__ import annotations

import unittest

from buybloc.engine import acceptable_refiners, allocate_member, run
from buybloc.models import (
    COERCED,
    HELD_BY_SUBSTITUTION,
    INVALID,
    SECURED,
    SHORTED,
    SUBSTITUTED,
    TERMS_SET,
    FederationPolicy,
    Member,
    RefinerOffer,
    clamp01,
)
from buybloc.registry import has_errors


def policy(**overrides) -> FederationPolicy:
    base = dict(
        price_ceiling=100.0,
        require_terms_compliance=True,
        min_set_fill_rate=0.9,
        guarantee_requires_dues=True,
    )
    base.update(overrides)
    return FederationPolicy(**base)


def member(
    member_id="m1",
    demand_units=1000.0,
    dues_paid=True,
    redesign_capacity=0.0,
    reservation_price=100.0,
) -> Member:
    return Member(
        member_id=member_id,
        name=member_id,
        demand_units=demand_units,
        dues_paid=dues_paid,
        redesign_capacity=redesign_capacity,
        reservation_price=reservation_price,
    )


def refiner(
    refiner_id="r1",
    price_per_unit=80.0,
    available_units=5000.0,
    terms_compliant=True,
) -> RefinerOffer:
    return RefinerOffer(
        refiner_id=refiner_id,
        name=refiner_id,
        price_per_unit=price_per_unit,
        available_units=available_units,
        terms_compliant=terms_compliant,
    )


def finding(result, member_id):
    return next(f for f in result.findings if f.member_id == member_id)


class TestClamp(unittest.TestCase):
    def test_clamp01(self):
        self.assertEqual(clamp01(-0.5), 0.0)
        self.assertEqual(clamp01(1.5), 1.0)
        self.assertEqual(clamp01(0.4), 0.4)


class TestAcceptableRefiners(unittest.TestCase):
    def test_non_compliant_excluded(self):
        accepted = acceptable_refiners(policy(), [refiner("r1", terms_compliant=False)])
        self.assertEqual(accepted, [])

    def test_above_ceiling_excluded(self):
        accepted = acceptable_refiners(policy(price_ceiling=100.0), [refiner("r1", price_per_unit=130.0)])
        self.assertEqual(accepted, [])

    def test_compliant_within_ceiling_kept_and_sorted_by_price(self):
        accepted = acceptable_refiners(policy(), [
            refiner("r-hi", price_per_unit=92.0),
            refiner("r-lo", price_per_unit=80.0),
        ])
        self.assertEqual([r.refiner_id for r in accepted], ["r-lo", "r-hi"])

    def test_compliance_check_can_be_disabled(self):
        accepted = acceptable_refiners(policy(require_terms_compliance=False),
                                       [refiner("r1", terms_compliant=False, price_per_unit=70.0)])
        self.assertEqual([r.refiner_id for r in accepted], ["r1"])


class TestAllocateMember(unittest.TestCase):
    def test_secured_when_capacity_meets_demand(self):
        accepted = acceptable_refiners(policy(), [refiner("r1", price_per_unit=80.0, available_units=2000.0)])
        rem = {"r1": 2000.0}
        f = allocate_member(accepted, member("m1", demand_units=1000.0), rem)
        self.assertEqual(f.status, SECURED)
        self.assertAlmostEqual(f.allocated_units, 1000.0)
        self.assertAlmostEqual(f.cost, 1000.0 * 80.0)
        self.assertAlmostEqual(rem["r1"], 1000.0)

    def test_cheapest_first_allocation(self):
        accepted = acceptable_refiners(policy(), [
            refiner("r-hi", price_per_unit=92.0, available_units=5000.0),
            refiner("r-lo", price_per_unit=80.0, available_units=5000.0),
        ])
        rem = {"r-hi": 5000.0, "r-lo": 5000.0}
        f = allocate_member(accepted, member("m1", demand_units=1000.0), rem)
        self.assertEqual([a.refiner_id for a in f.allocations], ["r-lo"])
        self.assertAlmostEqual(rem["r-lo"], 4000.0)

    def test_above_reservation_refiner_skipped(self):
        # only refiner priced 92, member reservation 90 -> cannot draw, full redesign covers
        accepted = acceptable_refiners(policy(), [refiner("r1", price_per_unit=92.0, available_units=5000.0)])
        rem = {"r1": 5000.0}
        f = allocate_member(accepted, member("m1", demand_units=1000.0,
                            reservation_price=90.0, redesign_capacity=1.0), rem)
        self.assertEqual(f.allocated_units, 0.0)
        self.assertEqual(f.status, SUBSTITUTED)

    def test_substituted_when_redesign_covers_shortfall(self):
        accepted = acceptable_refiners(policy(), [refiner("r1", price_per_unit=80.0, available_units=400.0)])
        rem = {"r1": 400.0}
        f = allocate_member(accepted, member("m1", demand_units=1000.0, redesign_capacity=0.7), rem)
        # allocated 400, shortfall 600, redesign 0.7*1000=700 -> substituted 600, unmet 0
        self.assertEqual(f.status, SUBSTITUTED)
        self.assertAlmostEqual(f.allocated_units, 400.0)
        self.assertAlmostEqual(f.substituted_units, 600.0)
        self.assertAlmostEqual(f.unmet_units, 0.0)

    def test_shorted_when_neither_supply_nor_redesign_enough(self):
        accepted = acceptable_refiners(policy(), [refiner("r1", price_per_unit=80.0, available_units=200.0)])
        rem = {"r1": 200.0}
        f = allocate_member(accepted, member("m1", demand_units=1000.0, redesign_capacity=0.3), rem)
        # allocated 200, shortfall 800, redesign 0.3*1000=300 -> substituted 300, unmet 500
        self.assertEqual(f.status, SHORTED)
        self.assertAlmostEqual(f.substituted_units, 300.0)
        self.assertAlmostEqual(f.unmet_units, 500.0)
        self.assertIn("redesign_partial", f.reasons)
        self.assertIn("insufficient_capacity", f.reasons)

    def test_no_acceptable_refiner_reason(self):
        f = allocate_member([], member("m1", demand_units=1000.0, redesign_capacity=0.0), {})
        self.assertEqual(f.status, SHORTED)
        self.assertIn("no_acceptable_refiner", f.reasons)

    def test_above_reservation_reason(self):
        accepted = acceptable_refiners(policy(), [refiner("r1", price_per_unit=92.0, available_units=5000.0)])
        rem = {"r1": 5000.0}
        f = allocate_member(accepted, member("m1", demand_units=1000.0,
                            reservation_price=90.0, redesign_capacity=0.0), rem)
        self.assertEqual(f.status, SHORTED)
        self.assertIn("above_reservation", f.reasons)


class TestRunAndVerdict(unittest.TestCase):
    def test_terms_set_when_supply_meets_demand(self):
        result = run(policy(), [member("m1", demand_units=1000.0)],
                     [refiner("r1", price_per_unit=80.0, available_units=2000.0)])
        self.assertEqual(result.posture.verdict, TERMS_SET)
        self.assertEqual(result.posture.secured_count, 1)
        self.assertAlmostEqual(result.posture.leverage_index, 1.0)

    def test_held_by_substitution_when_no_acceptable_refiner_but_redesign_covers(self):
        # only a coercive refiner; member fully redesign-capable
        result = run(policy(), [member("m1", demand_units=1000.0, redesign_capacity=1.0)],
                     [refiner("r1", terms_compliant=False, price_per_unit=50.0, available_units=9000.0)])
        self.assertEqual(result.posture.acceptable_refiner_count, 0)
        self.assertEqual(result.posture.verdict, HELD_BY_SUBSTITUTION)
        self.assertAlmostEqual(result.posture.total_allocated, 0.0)
        self.assertAlmostEqual(result.posture.leverage_index, 1.0)

    def test_coerced_when_no_supply_and_low_redesign(self):
        result = run(policy(), [member("m1", demand_units=1000.0, redesign_capacity=0.1)],
                     [refiner("r1", terms_compliant=False)])
        self.assertEqual(result.posture.verdict, COERCED)
        self.assertGreater(result.posture.total_unmet, 0.0)

    def test_coerced_exit_on_total_block(self):
        # no refiners at all, no redesign
        result = run(policy(), [member("m1", demand_units=1000.0, redesign_capacity=0.0)], [])
        self.assertEqual(result.posture.verdict, COERCED)

    def test_leverage_index_formula(self):
        # allocated 600 + substituted 200 over demand 1000 = 0.8
        result = run(policy(min_set_fill_rate=0.95),
                     [member("m1", demand_units=1000.0, redesign_capacity=0.2)],
                     [refiner("r1", price_per_unit=80.0, available_units=600.0)])
        self.assertAlmostEqual(result.posture.leverage_index, 0.8, places=6)
        self.assertEqual(result.posture.verdict, COERCED)  # 0.8 < 0.95

    def test_dues_members_served_before_non_dues(self):
        # scarce capacity (1000); dues member (demand 1000) should win it over non-dues
        m_dues = member("m-dues", demand_units=1000.0, dues_paid=True, redesign_capacity=0.0)
        m_free = member("m-free", demand_units=1000.0, dues_paid=False, redesign_capacity=0.0)
        result = run(policy(), [m_free, m_dues],
                     [refiner("r1", price_per_unit=80.0, available_units=1000.0)])
        self.assertEqual(finding(result, "m-dues").status, SECURED)
        self.assertEqual(finding(result, "m-free").status, SHORTED)

    def test_non_dues_served_when_capacity_remains(self):
        m_dues = member("m-dues", demand_units=1000.0, dues_paid=True)
        m_free = member("m-free", demand_units=1000.0, dues_paid=False)
        result = run(policy(), [m_free, m_dues],
                     [refiner("r1", price_per_unit=80.0, available_units=5000.0)])
        self.assertEqual(finding(result, "m-free").status, SECURED)

    def test_findings_in_input_order(self):
        ms = [member("m-a", demand_units=500.0), member("m-b", demand_units=500.0)]
        result = run(policy(), ms, [refiner("r1", available_units=5000.0)])
        self.assertEqual([f.member_id for f in result.findings], ["m-a", "m-b"])

    def test_coercive_refiner_wins_no_volume(self):
        # cheap coercive refiner present but excluded; compliant pricier one used
        result = run(policy(), [member("m1", demand_units=1000.0, reservation_price=100.0)],
                     [refiner("r-coercive", terms_compliant=False, price_per_unit=50.0, available_units=9000.0),
                      refiner("r-ok", terms_compliant=True, price_per_unit=90.0, available_units=2000.0)])
        f = finding(result, "m1")
        self.assertEqual([a.refiner_id for a in f.allocations], ["r-ok"])
        self.assertEqual(result.posture.acceptable_refiner_count, 1)
        self.assertEqual(result.posture.refiner_count, 2)


class TestBlockingInputs(unittest.TestCase):
    def test_no_members_blocks(self):
        result = run(policy(), [], [refiner("r1")])
        self.assertEqual(result.posture.verdict, INVALID)
        self.assertTrue(any(i.code == "no_members" for i in result.issues))
        self.assertEqual(result.findings, [])

    def test_duplicate_member_blocks(self):
        result = run(policy(), [member("m1"), member("m1")], [refiner("r1")])
        self.assertTrue(any(i.code == "duplicate_member" for i in result.issues))
        self.assertTrue(has_errors(result.issues))
        self.assertEqual(result.findings, [])

    def test_duplicate_refiner_blocks(self):
        result = run(policy(), [member("m1")], [refiner("r1"), refiner("r1")])
        self.assertTrue(any(i.code == "duplicate_refiner" for i in result.issues))

    def test_negative_demand_blocks(self):
        result = run(policy(), [member("m1", demand_units=-1.0)], [refiner("r1")])
        self.assertTrue(any(i.code == "negative_demand" for i in result.issues))

    def test_redesign_out_of_range_blocks(self):
        result = run(policy(), [member("m1", redesign_capacity=1.5)], [refiner("r1")])
        self.assertTrue(any(i.code == "redesign_capacity_range" for i in result.issues))

    def test_negative_price_blocks(self):
        result = run(policy(), [member("m1")], [refiner("r1", price_per_unit=-1.0)])
        self.assertTrue(any(i.code == "negative_price" for i in result.issues))

    def test_bad_min_set_fill_rate_blocks(self):
        result = run(policy(min_set_fill_rate=1.5), [member("m1")], [refiner("r1")])
        self.assertTrue(any(i.code == "min_set_fill_rate_range" for i in result.issues))


class TestEvidence(unittest.TestCase):
    def test_one_evidence_item_per_member(self):
        result = run(policy(), [member("m1"), member("m2")], [refiner("r1", available_units=5000.0)])
        self.assertEqual(len(result.findings), 2)
        self.assertEqual(sorted(e.member_id for e in result.evidence), ["m1", "m2"])


if __name__ == "__main__":
    unittest.main()
