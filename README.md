![BuyBloc infographic](assets/buybloc_infographic.svg)

# BuyBloc

[![CI](https://github.com/sadpig70/buybloc/actions/workflows/ci.yml/badge.svg)](https://github.com/sadpig70/buybloc/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

BuyBloc makes **buyers set the terms**. Processors hold coercive leverage over fragmented
buyers — so reverse it: a demand-side federation aggregates member volume into one bloc,
dictates the terms a refiner must meet to win any volume, guarantees allocation to
dues-paying members, and routes around coercion with magnet-free redesign capacity. For a
batch of members and refiner offers it answers:

> **Which refiners win volume on the bloc's terms, who gets guaranteed allocation, how much demand is covered by redesign instead, and does the federation hold its leverage?**

It aggregates demand, screens refiners against the bloc's reservation terms, allocates
guaranteed supply cheapest-first, covers shortfalls with redesign, and emits a posture
verdict: `terms_set`, `held_by_substitution`, or `coerced`.

## The Insight

A three-step transform on the `L9_Counterfactual` that processors hold coercive leverage:

- **`L1` direction reversal** — reverse *who sets the terms*: a refiner wins volume only
  if it is governance-compliant and at or below the bloc's price ceiling. A coercive or
  price-gouging refiner wins **zero** volume.
- **`L9` scale shift** — scale from a single OEM to a **thousand-firm bloc**. Demand is
  pooled and **dues-paying members get guaranteed allocation**; non-dues members get only
  residual capacity.
- **`L17` constraint substitution** — swap the binding constraint from *processing
  capacity* to *design-substitution capacity*: members cover shortfalls with **magnet-free
  redesign**, so the bloc holds leverage even when no acceptable refiner can supply.

This is the EVX consensus + innovation winner (12 of 12 personas).

## What Makes It Different (vs a two-sided exchange)

A clearing exchange matches supply offers ↔ demand bids pairwise. BuyBloc is **one-sided
collective leverage** (monopsony bargaining):

1. **Buyers dictate terms** — only refiners meeting the bloc's reservation terms are
   eligible; the rest win nothing.
2. **Dues gate the guarantee** — pooled demand is allocated to dues-payers first, the
   cartel free-rider defense.
3. **Redesign is the escape** — `L17` substitution covers shortfall, so demand met "on
   bloc terms" includes magnet-free redesign, not just refiner supply.

The regulated audit surface (R2) is first-class: every allocation, substitution, and term
decision emits an evidence line with the breakdown and reasons.

## Quickstart

No dependencies. Either install it (`pip install -e .` inside a virtualenv) or run from the
checkout with `PYTHONPATH=src`:

```bash
export PYTHONPATH=src
python -m buybloc sample --output examples/batch_sample.json
python -m buybloc run    --input examples/batch_sample.json
python -m buybloc run    --input examples/batch_sample.json --allocation pooled
python -m buybloc report --input examples/batch_sample.json --output examples/buybloc_report.md
python -m buybloc stress --input examples/batch_sample.json
```

| Exit code | Meaning |
|---|---|
| `0` | the bloc holds (`terms_set` / `held_by_substitution`); for `stress`, no single point of failure |
| `1` | `coerced`; for `stress`, losing some one refiner would coerce the bloc |
| `2` | `invalid` input (reasons on stderr and in `issues`) or an unreadable file |

## Batch Spec

```json
{
  "policy": {
    "price_ceiling": 100.0, "require_terms_compliance": true,
    "min_set_fill_rate": 0.9, "guarantee_requires_dues": true
  },
  "members": [
    { "member_id": "m-mid", "demand_units": 3000.0, "dues_paid": true,
      "redesign_capacity": 0.5, "reservation_price": 90.0 }
  ],
  "refiners": [
    { "refiner_id": "r-compliant", "price_per_unit": 80.0, "available_units": 6000.0,
      "terms_compliant": true }
  ]
}
```

## How It Works

```
acceptable refiners = { r : (not require_compliance OR r.terms_compliant)
                            AND r.price_per_unit <= price_ceiling }     # L1: buyers set terms
                       sorted by (price, refiner_id)

order members: dues-payers first, then by -demand                       # L9: guaranteed pool

for each member (cheapest acceptable refiner first, <= reservation):
  allocated     = greedy fill up to demand, deducting finite capacity
  shortfall     = demand - allocated
  substituted   = min(shortfall, redesign_capacity * demand)            # L17: redesign escape
  unmet         = shortfall - substituted
  status:
    allocated >= demand   -> secured
    unmet <= 0            -> substituted
    otherwise            -> shorted

federation:
  leverage_index = (Σ allocated + Σ substituted) / Σ demand
  verdict:
    leverage >= min_set_fill_rate AND allocated > 0  -> terms_set
    leverage >= min_set_fill_rate AND allocated == 0 -> held_by_substitution
    otherwise                                        -> coerced (exit 1)
    input failed validation                          -> invalid (exit 2)
```

### Strict input

Input is parsed strictly. Each of these is a blocking issue — verdict `invalid`, exit `2`,
reasons listed in `issues` — never a stack trace and never a silent default:

- an unknown field anywhere (a typo like `redesing_capacity` would otherwise be ignored);
- a wrong type — `"dues_paid": "false"` is a string, not a boolean;
- a missing required field: `member_id`, `demand_units`, `reservation_price`,
  `refiner_id`, `price_per_unit`, `available_units` (a missing price must never default
  to `0`, which would make that refiner win every unit);
- NaN / Infinity, a negative magnitude, a fraction outside `[0, 1]`, a duplicate id, or an
  unknown `allocation`.

### Allocation strategies

`policy.allocation` (or `--allocation`) picks how acceptable supply is divided. Both serve
guaranteed (dues) members strictly before the rest.

- **`greedy`** (default) — one member at a time, largest first, each taking the cheapest
  refiner it will pay for. Fast and easy to explain, but myopic: a large member with a high
  reservation price can consume cheap supply that smaller, more price-constrained members
  needed, pushing them onto redesign.
- **`pooled`** — the whole pool is solved at once as a min-cost flow, lexicographically:
  least unmet guaranteed demand → most refiner supply to guaranteed members → least unmet
  residual demand → most supply to residual members → lowest cost. Demand that redesign
  cannot cover is filled first. Members facing the same options share their group's
  supply pro-rata. It is never worse than `greedy` for guaranteed members.

On the sample, `pooled` secures **all three** dues members (greedy secures one and pushes
3,000 units onto redesign) by routing `m-anchor` to the 92-priced refiner. The leftover
for the non-dues member shrinks, and the bloc-wide verdict becomes `coerced` (leverage
0.89 < 0.9) — greedy's `terms_set` was bought by dues members redesigning so a free-rider
could buy.

### Stress test

`stress` re-runs the federation once per acceptable refiner with that refiner removed and
reports each scenario's verdict and leverage drop. A refiner whose exit flips the bloc to
`coerced` is a **single point of failure** — the dependence the bloc exists to remove.

### Audit trail

`run` output and the report include `refiner_screening`: every refiner, whether it met the
bloc's terms, why not (`non_compliant`, `above_ceiling`), and the units it was awarded.

## MVP Scope

BuyBloc produces an **allocation plan and a leverage posture under a declared policy, not
a binding supply contract, a price-fixing agreement, an antitrust clearance, or a
settlement of funds**. It aggregates, screens, allocates, and flags; it does not reserve
supply or move money.

## Provenance

BuyBloc is the concrete beachhead of `IDEA-012` (Demand-Side Magnet Cartel: Buyers Set the
Terms — EVX-20260607-007 winner, 12 votes), reached via the
`L1_DirectionReversal → L9_ScaleShift → L17_ConstraintSubstitute` lens stack
(`CIX-20260607-001 ← IDX-20260607-001 ← TCX-20260606-001`). It is a sibling of
[WasteStack](https://github.com/sadpig70/wastestack),
[FailureFutures](https://github.com/sadpig70/failfutures),
[PowerRoam](https://github.com/sadpig70/powerroam),
[CoverGate](https://github.com/sadpig70/covergate),
[ColdMkh](https://github.com/sadpig70/coldmkh),
[GenCert](https://github.com/sadpig70/gencert),
[RoboTrace](https://github.com/sadpig70/robotrace),
[InferMesh](https://github.com/sadpig70/infermesh),
[CertMesh](https://github.com/sadpig70/certmesh),
[SettleMesh](https://github.com/sadpig70/settlemesh),
[SpendMesh](https://github.com/sadpig70/spendmesh),
[ReleaseMesh](https://github.com/sadpig70/releasemesh),
[ClimateMesh](https://github.com/sadpig70/climatemesh),
[SovMesh](https://github.com/sadpig70/sovmesh),
[FlowMesh](https://github.com/sadpig70/flowmesh), and
[SignalMesh](https://github.com/sadpig70/signalmesh).

## License

MIT — see [LICENSE](LICENSE).
