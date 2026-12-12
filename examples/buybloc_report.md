# BuyBloc Federation Report

- **Verdict: TERMS_SET** (allocation: greedy)
- Members: 4 | secured: 2 | substituted: 2 | shorted: 0
- Refiners: 4 | acceptable on bloc terms: 2
- Demand met on bloc terms: allocated 8500 + substituted 3000 / demand 11500 (**leverage 1**) | unmet 0
- Cost: 710000 | avg price/unit: 83.53

## Refiner Screening

| Refiner | On bloc terms | Reasons | Units awarded |
|---|---|---|---|
| r-compliant-cheap | True | - | 6000 |
| r-compliant-mid | True | - | 2500 |
| r-coercive | False | non_compliant | 0 |
| r-gouger | False | above_ceiling | 0 |

## Member Allocations

| Member | Status | Demand | Allocated | Substituted | Unmet | Cost | Dues | Reasons |
|---|---|---|---|---|---|---|---|---|
| m-anchor | secured | 4000 | 4000 | 0 | 0 | 3.2e+05 | True | - |
| m-mid | substituted | 3000 | 2000 | 1000 | 0 | 1.6e+05 | True | redesign_substituted |
| m-small | substituted | 2000 | 0 | 2000 | 0 | 0 | True | redesign_substituted |
| m-freerider | secured | 2500 | 2500 | 0 | 0 | 2.3e+05 | False | - |

## Evidence Trail

- `m-anchor` — demand 4000 dues True resv 95 redesign 0.2 -> secured; allocated 4000 substituted 0 unmet 0 cost 3.2e+05 allocs [r-compliant-cheap:4000@80]
- `m-mid` — demand 3000 dues True resv 90 redesign 0.5 -> substituted; allocated 2000 substituted 1000 unmet 0 cost 1.6e+05 allocs [r-compliant-cheap:2000@80] [redesign_substituted]
- `m-small` — demand 2000 dues True resv 85 redesign 1 -> substituted; allocated 0 substituted 2000 unmet 0 cost 0 allocs [-] [redesign_substituted]
- `m-freerider` — demand 2500 dues False resv 100 redesign 0.1 -> secured; allocated 2500 substituted 0 unmet 0 cost 2.3e+05 allocs [r-compliant-mid:2500@92]

---

> Allocation plan only. BuyBloc aggregates member demand, screens refiner offers against the federation's declared reservation terms, allocates finite supply to members, and covers shortfalls with declared redesign capacity; it is not a binding supply contract, a price-fixing agreement, an antitrust clearance, or a settlement of funds, and it does not reserve supply or move money.
