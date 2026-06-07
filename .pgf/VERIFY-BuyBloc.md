# VERIFY — BuyBloc

> 3-perspective cross-verification of the BuyBloc MVP against `DESIGN-BuyBloc.md`.
> Verdict: **passed**. Date: 2026-06-07.

## 1. Acceptance Criteria

From the DESIGN project-level criteria:

| Criterion | Result |
|---|---|
| `sample` / `run` / `report` smoke chain succeeds | pass — all three exit 0 on the sample batch |
| `unittest discover -s tests` passes | pass — 34 tests, `OK` |
| sample → `terms_set`; coercive + above-ceiling refiners win zero volume; dues first; shortfalls via redesign | pass — verdict TERMS_SET, acceptable 2 of 4 refiners, secured 2 + substituted 2, leverage 1.0 |
| no acceptable refiner but full redesign → `held_by_substitution` | pass — `test_held_by_substitution_when_no_acceptable_refiner_but_redesign_covers` |
| no acceptable refiner and low redesign → `coerced` + nonzero exit | pass — `test_coerced_when_no_supply_and_low_redesign`, CLI `test_run_coerced_exits_one` (rc=1) |
| dues members served before non-dues | pass — `test_dues_members_served_before_non_dues`, `test_non_dues_served_when_capacity_remains` |
| coercive refiner wins no volume | pass — `test_coercive_refiner_wins_no_volume` (acceptable 1 of 2) |
| report has posture + per-member allocation + acceptable/total refiners + leverage + named evidence + disclaimer | pass — verified in `examples/buybloc_report.md` |
| unknown field / negative magnitude / fraction outside [0,1] / out-of-range threshold → blocking issue, no stack trace | pass — `negative_demand`, `redesign_capacity_range`, `negative_price`, `min_set_fill_rate_range`, `duplicate_*` return blocking, no traceback |

From the engine PPR acceptance_criteria:

| Criterion | Result |
|---|---|
| acceptable = compliant AND ≤ ceiling, sorted by price | pass — `TestAcceptableRefiners` (4 tests) |
| draw only from refiners ≤ member reservation; cheapest-first; finite capacity deduction | pass — `test_cheapest_first_allocation`, `test_above_reservation_refiner_skipped` |
| substituted = min(shortfall, redesign × demand); unmet = shortfall − substituted | pass — `test_substituted_when_redesign_covers_shortfall`, `test_shorted_when_neither_supply_nor_redesign_enough` |
| status SECURED / SUBSTITUTED / SHORTED with correct reasons | pass — `TestAllocateMember` (8 tests) |
| leverage_index = (allocated + substituted) / demand | pass — `test_leverage_index_formula` (0.8) |
| verdict TERMS_SET / HELD_BY_SUBSTITUTION / COERCED | pass — `TestRunAndVerdict` |
| every member emits one evidence line; findings in input order | pass — `test_one_evidence_item_per_member`, `test_findings_in_input_order` |

## 2. Code Quality

- Deterministic core: no `AI_` call at run time; the term screen is an exact compliance +
  ceiling gate, allocation is greedy cheapest-first against finite capacity, and
  substitution and the leverage index are exact arithmetic (PG rule honored). Every
  allocation is reproducible — the R2 audit surface.
- **L1 direction reversal is carried by code**: `acceptable_refiners` admits only refiners
  meeting the bloc's terms; a coercive or above-ceiling refiner is excluded from
  allocation entirely (`test_coercive_refiner_wins_no_volume`).
- **L9 scale shift is carried by code**: demand is pooled and dues-payers are ordered
  before non-dues (`order_key`), so scarce capacity goes to the guaranteed pool first
  (`test_dues_members_served_before_non_dues`).
- **L17 constraint substitution is carried by code**: shortfall is covered by
  `redesign_capacity × demand`; a member with enough redesign capacity stays whole even
  with no acceptable refiner (`test_held_by_substitution_*`).
- **Free-rider defense**: non-dues members never preempt dues members; they take residual
  capacity only.
- The allocation deducts a shared `remaining` capacity map, so finite supply cannot be
  double-allocated across members.
- Frozen dataclasses, typed `from_dict`, mirrors the sibling MVP package idiom.
- The registry never raises on bad domain data; only I/O errors surface as exit 2.

## 3. Architecture

DESIGN Gantree ↔ implementation:

| DESIGN node | Implementation |
|---|---|
| Models | `models.py` (Member, RefinerOffer, FederationPolicy, MemberFinding, FederationPosture) |
| Registry | `registry.py` (validate / has_errors) |
| Engine (DemandFederation / TermSetter / Allocator / SubstitutionEscape / Run) | `engine.py::acceptable_refiners`, `allocate_member`, `run`, `_aggregate` |
| Report | `engine.py::render_markdown` |
| Cli | `cli.py` (sample/run/report) |
| Packaging | `pyproject.toml`, `.github/workflows/ci.yml`, `LICENSE`, `.gitignore` |

Structure matches the design; `L1_DirectionReversal` shows up as the acceptable-refiner
term screen, `L9_ScaleShift` as the dues-first demand pooling, and
`L17_ConstraintSubstitute` as the redesign substitution escape.

## Verification Commands

```powershell
PYTHONPATH=src python -m unittest discover -s tests -v
PYTHONPATH=src python -m buybloc sample --output examples/batch_sample.json
PYTHONPATH=src python -m buybloc run --input examples/batch_sample.json
PYTHONPATH=src python -m buybloc report --input examples/batch_sample.json --output examples/buybloc_report.md
```
