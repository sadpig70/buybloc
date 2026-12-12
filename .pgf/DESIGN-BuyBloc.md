# DESIGN — BuyBloc (Demand-Side Magnet Cartel)

> Source idea: `IDEA-012` — Demand-Side Magnet Cartel: Buyers Set the Terms (standalone, EVX-20260607-007 winner, 12 votes).
> Origin layer: `L9_Counterfactual`. Lens stack: `L1_DirectionReversal → L9_ScaleShift → L17_ConstraintSubstitute`.
> Round chain: `SDX v1.0-union -> TCX-20260606-001 -> IDX-20260607-001 -> CIX-20260607-001 -> EVX-20260607-007`.
> Built: 2026-06-07. Owner: 정욱님. Unit spec: `_workspace/SPEC-BuyBloc.md`.

## 0. The Tension and the Demand-Federation Beachhead

**Processors hold coercive leverage over buyers** — a refiner dictates price and terms to
fragmented OEMs who each lack the volume to push back. BuyBloc's answer: **reverse the
leverage, aggregate the demand, and route around coercion with redesign**. Three lens
moves turn that tension into a market:

- **`L1` direction reversal** — reverse *who sets the terms*. Not the refiner, but the
  **buyer federation**: a refiner wins volume only if it meets the bloc's reservation
  terms (governance-compliant and at or below the price ceiling). A coercive or
  price-gouging refiner wins **zero** volume.
- **`L9` scale shift** — scale from a single OEM to a **thousand-firm continental bloc**.
  Demand is pooled; **dues-paying members get guaranteed allocation**, non-dues members
  get only residual capacity (the cartel free-rider defense).
- **`L17` constraint substitution** — swap the binding constraint from *processing
  capacity* to *design-substitution capacity*. A member covers any shortfall with
  **magnet-free redesign capacity**, so the bloc holds leverage even when no acceptable
  refiner can supply.

Following the SPEC's risk mitigations (R1: one narrow beachhead with published adapter
boundaries; R2: ship evidence logs and audit exports as the first product surface),
BuyBloc is a single deterministic aggregate + allocate node:

**Given a batch of members (demand, dues, redesign capacity, reservation price), refiner
offers (price, capacity, terms compliance), and a federation policy, aggregate demand,
screen refiners against the bloc's reservation terms, allocate guaranteed supply
cheapest-first to dues-payers then residual to others, cover shortfalls with redesign, and
aggregate to a leverage verdict** — with an auditable evidence trail.

Scope discipline (mirrors the siblings): BuyBloc produces an **allocation plan and a
leverage posture under a declared policy, not a binding supply contract, a price-fixing
agreement, an antitrust clearance, or a settlement of funds**. It aggregates, screens,
allocates, and flags; it does not reserve supply or move money.

## 0.1 The SPEC Risks, Forced into Code

- **R1 — scope bloat (convergence platform).** The core does only
  `aggregate → set-terms → allocate → substitute`. The whole domain is the
  `Member`/`RefinerOffer` feature contract; a second commodity (semiconductor substrate,
  lithium) is a new feature adapter, not a change to the engine.
- **R2 — regulated buyers need proof.** Every allocation, substitution, and term decision
  emits an evidence line with the breakdown and reasons; the report *is* the audit-export
  surface.
- **R-cartel — free-riders.** Only dues-paying members get guaranteed allocation; non-dues
  members are served from residual capacity only.
- **R-leverage — coercion recurs.** A refiner that is non-compliant or above the price
  ceiling wins no volume; a member's redesign capacity covers shortfall, so dependence on
  any single refiner falls.

## 0.2 The Decisive Difference from a Two-Sided Exchange (vs coldmkh)

The sibling `coldmkh` is a **two-sided clearing exchange** — supply offers ↔ demand bids,
matched pairwise by bid-priority clearing. BuyBloc is **one-sided collective leverage**:
a single buyer bloc aggregates demand to *dictate* the terms a refiner must meet (`L1`),
pools demand with dues-gated guarantees (`L9`), and escapes via redesign substitution
(`L17`) — an axis with no analog in a clearing exchange. Monopsony bargaining, not
bilateral matching.

## 1. Gantree

```
BuyBloc // demand-side cartel: buyers set the terms (in-progress) @v:0.1
    Models // frozen dataclasses + status/verdict constants (done)
        Member // demand + dues + redesign capacity + reservation price (done)
        RefinerOffer // price + capacity + terms compliance (done)
        FederationPolicy // price ceiling, compliance, dues gate, fill threshold (done)
        MemberFinding // per-member allocation outcome (done)
        FederationPosture // verdict + counts + leverage index (done)
    Registry // deterministic input validation (done)
        validate // policy/member/refiner range + duplicate checks (done)
        has_errors // any error-severity issue (done)
    Engine // aggregate -> set terms -> allocate -> substitute (done)
        DemandFederation // pool dues + residual demand [L9] (done)
        TermSetter // acceptable_refiners: compliant AND <= price ceiling [L1] (done)
        Allocator // cheapest-first fill, dues first, finite capacity deduction (done)
        SubstitutionEscape // shortfall <= redesign_capacity * demand [L17] (done)
        Run // run the whole federation + build evidence (done)
    Report // markdown federation report (audit surface, R2) (done)
    Cli // sample / run / report (done)
    Packaging // pyproject + CI matrix 3.10-3.12 + LICENSE + gitignore (done)
```

## 2. PPR — Core Logic

```python
def acceptable_refiners(policy, refiners) -> list[RefinerOffer]:
    """Refiners that meet the bloc's reservation terms — buyers set the terms (L1)."""
    # acceptance_criteria:
    #   - require_terms_compliance and not terms_compliant -> excluded
    #   - price_per_unit > price_ceiling -> excluded
    #   - kept refiners sorted by (price_per_unit, refiner_id)

def allocate_member(accepted, member, remaining) -> MemberFinding:
    """Fill one member cheapest-first, then redesign escape."""
    # acceptance_criteria:
    #   - draw only from refiners with price <= member.reservation_price
    #   - greedy cheapest-first up to demand, deduct finite remaining capacity
    #   - substituted = min(shortfall, redesign_capacity * demand)  (L17)
    #   - unmet = shortfall - substituted
    #   - status: allocated>=demand -> SECURED; unmet<=0 -> SUBSTITUTED; else SHORTED
    #   - reasons: no_acceptable_refiner / above_reservation / insufficient_capacity / redesign_*

def run(policy, members, refiners) -> FederationResult:
    """aggregate -> set terms -> allocate -> substitute over the federation."""
    # acceptance_criteria:
    #   - blocking validation error -> verdict INVALID, empty findings, issues listed, exit 2
    #   - dues members allocated before non-dues when guarantee_requires_dues (L9)
    #   - leverage_index = (allocated + substituted) / demand
    #   - verdict: leverage>=min AND allocated>0 -> TERMS_SET;
    #              leverage>=min AND allocated==0 -> HELD_BY_SUBSTITUTION; else COERCED
    #   - every member emits exactly one evidence line; findings in input order
```

## 3. Project-Level Acceptance Criteria

- `sample` / `run` / `report` smoke chain succeeds on the sample batch.
- `unittest discover -s tests` passes on Python 3.10–3.12.
- Sample batch → `terms_set`: a coercive refiner and an above-ceiling refiner win zero
  volume; dues members are served first; shortfalls are covered by redesign.
- No acceptable refiner but full redesign → `held_by_substitution`.
- No acceptable refiner and low redesign → `coerced` + nonzero exit.
- Unknown field / negative magnitude / fraction outside [0,1] / out-of-range threshold →
  blocking issue, no stack trace.
- Report has posture + per-member allocation + acceptable-vs-total refiner count + leverage
  index + named evidence + disclaimer.
