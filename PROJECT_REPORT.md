# BuyBloc Project Report

## Summary

BuyBloc was created from one IdeaFirst idea (per `_workspace/SPEC-BuyBloc.md`):
`IDEA-012 Demand-Side Magnet Cartel: Buyers Set the Terms` (EVX-20260607-007 consensus +
innovation winner, 12 of 12 personas), reached via the
`L1_DirectionReversal → L9_ScaleShift → L17_ConstraintSubstitute` lens stack from the
`L9_Counterfactual` insight that processors hold coercive leverage over buyers.

It is a local CLI MVP that makes buyers set the terms. It consumes a JSON batch (a
federation policy, members carrying demand/dues/redesign/reservation, and refiner offers),
aggregates demand, screens refiners against the bloc's reservation terms, allocates
guaranteed supply cheapest-first to dues-payers then residual to others, covers shortfalls
with magnet-free redesign, aggregates to a verdict (`terms_set` / `held_by_substitution` /
`coerced`), and emits an auditor-readable Markdown federation report.

## Why This Mechanism

If a processor can coerce fragmented buyers, aggregate the buyers and reverse the leverage.
Three lens moves make a market out of the coercion: reverse who sets the terms so a refiner
wins volume only on the bloc's terms (`L1`), scale a single OEM into a thousand-firm
federation with dues-gated guarantees (`L9`), and substitute the binding constraint to
design-substitution capacity so redesign routes around coercion (`L17`). The EVX judges
scored it the unanimous winner precisely because a buyer-side federation that dictates
terms and routes around coercion via magnet-free redesign reverses the leverage no baseline
inverted (jaccard 0.114, closest baseline supply-side governance — the opposite side).

## The SPEC Risks, Carried by Code

- **R1 — scope bloat (convergence platform).** The core does only
  `aggregate → set-terms → allocate → substitute`; the whole domain is the
  `Member`/`RefinerOffer` feature contract. A second commodity (semiconductor substrate,
  lithium) is a new feature adapter, never an engine change.
- **R2 — regulated buyers need proof.** Every allocation, substitution, and term decision
  emits an evidence line; the report is the audit-export surface.
- **R-cartel — free-riders.** Only dues-paying members get guaranteed allocation; non-dues
  members take residual capacity only (the sample's `m-freerider`).
- **R-leverage — coercion recurs.** A non-compliant or above-ceiling refiner wins zero
  volume (the sample's `r-coercive` and `r-gouger`); redesign covers shortfall.

## What Makes It Different (vs coldmkh)

BuyBloc is **not** a two-sided clearing exchange. `coldmkh` matches supply offers ↔ demand
bids pairwise; BuyBloc is one-sided collective leverage — a single bloc aggregates demand
to dictate terms (`L1`), pools it with dues-gated guarantees (`L9`), and escapes via
redesign substitution (`L17`), an axis with no analog in a clearing exchange.

## Implemented

- Python package under `src/buybloc`.
- CLI commands: `sample`, `run`, `report`.
- Typed domain models (Member, RefinerOffer, FederationPolicy, MemberFinding,
  FederationPosture).
- Deterministic registry validator and the federation engine (DemandFederation /
  TermSetter / Allocator / SubstitutionEscape); no run-time `AI_` calls.
- Term screen, cheapest-first allocation with finite capacity deduction, dues-gated
  ordering, redesign substitution, and the leverage index.
- Verdict logic: `terms_set` / `held_by_substitution` / `coerced` (leverage below
  threshold → coerced).
- Markdown report with per-member allocations, acceptable-vs-total refiner counts, leverage
  index, and an evidence trail.
- Example batch and report under `examples/`.
- Unit tests under `tests/` (34 tests).
- PGF artifacts under `.pgf/` (DESIGN, status, VERIFY).

## Verification

`passed` — see `.pgf/VERIFY-BuyBloc.md`.

- `python -m unittest discover -s tests -v` → 34 tests, OK
- `python -m buybloc sample --output examples/batch_sample.json`
- `python -m buybloc run --input examples/batch_sample.json` (rc 0, verdict TERMS_SET)
- `python -m buybloc report --input examples/batch_sample.json --output examples/buybloc_report.md`
- coerced batch → rc 1

The term screen, cheapest-first allocation, dues ordering, redesign substitution, leverage
verdict aggregation, and blocking-input cases were all checked.

## GitHub Preparation

- Repository target: `https://github.com/sadpig70/buybloc`
- README top image at `assets/buybloc_infographic.svg`.
- GitHub Actions CI at `.github/workflows/ci.yml` (matrix 3.10–3.12).
- MIT `LICENSE` and aligned package metadata.

## MVP Scope Boundary

BuyBloc produces an allocation plan and a leverage posture under a declared policy, not a
binding supply contract, a price-fixing agreement, an antitrust clearance, or a settlement
of funds. It aggregates, screens, allocates, and flags; it does not reserve supply or move
money.

## Next Milestone

- Add a second commodity feature adapter (semiconductor substrate / lithium) to exercise
  the domain boundary (X1 vertical specialization).
- Add a governance marketplace so auditors/regulators publish acceptance modules on top of
  the federation terms (X2).
- Add multi-round negotiation so refiners can counter the bloc's terms across rounds.
- Add proportional/priority allocation policies within the dues pool beyond demand-desc.
- Add audit export formats (CSV / signed JSON) and a dues-ledger persistence mode.
