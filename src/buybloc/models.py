"""BuyBloc data models.

Processors hold coercive leverage over buyers. BuyBloc reverses it: a demand-side
federation aggregates member volume into one bloc, dictates the supply terms a refiner
must meet to win any volume, allocates guaranteed supply to dues-paying members, and lets
members route around coercion with magnet-free redesign capacity. Everything is computed
deterministically so any allocation plan is reproducible and auditable (the regulated
audit surface, DESIGN R2).

The contract between a commodity domain and the one engine is ``Member`` (a buyer's
demand + dues + redesign capacity) and ``RefinerOffer`` (a supplier's price, capacity,
and terms compliance). A second commodity (semiconductor substrate, lithium) is a new
feature adapter, never a change to the engine (DESIGN R1).

The decisive moves: a refiner wins volume only if it meets the bloc's reservation terms
(L1_DirectionReversal — buyers set the terms); demand is pooled and dues-payers get
guaranteed allocation (L9_ScaleShift — single OEM to a federation); and unmet demand is
covered by redesign capacity (L17_ConstraintSubstitute — leverage lives in
design-substitution, not processing capacity).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

# Per-member outcome.
SECURED = "secured"            # demand met by refiner allocation on bloc terms
SUBSTITUTED = "substituted"    # shortfall covered by magnet-free redesign
SHORTED = "shorted"            # residual demand unmet — coerced

# Federation verdicts.
TERMS_SET = "terms_set"                  # acceptable refiner met enough guaranteed demand
HELD_BY_SUBSTITUTION = "held_by_substitution"  # no refiner, but redesign covered demand
COERCED = "coerced"                      # demand unmet on bloc terms — leverage failed
INVALID = "invalid"                      # input failed validation — nothing was allocated

# Allocation strategies.
GREEDY = "greedy"    # members filled one at a time (dues first, largest first), cheapest-first
POOLED = "pooled"    # whole pool solved at once (min-cost flow): least coercion, then most supply
ALLOCATION_STRATEGIES = (GREEDY, POOLED)

EPS = 1e-9


def clamp01(x: float) -> float:
    """Clamp a value into the unit interval [0, 1]."""
    if x < 0.0:
        return 0.0
    if x > 1.0:
        return 1.0
    return x


@dataclass(frozen=True)
class Member:
    """One buyer in the federation (demand side)."""

    member_id: str
    name: str
    demand_units: float        # units of the commodity needed
    dues_paid: bool            # only dues-payers get guaranteed allocation (L9)
    redesign_capacity: float   # [0,1] fraction of demand satisfiable magnet-free (L17)
    reservation_price: float   # max per-unit price this member will accept
    metadata: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Member":
        return cls(
            member_id=str(data["member_id"]),
            name=str(data.get("name", "")),
            demand_units=float(data.get("demand_units", 0.0)),
            dues_paid=bool(data.get("dues_paid", False)),
            redesign_capacity=float(data.get("redesign_capacity", 0.0)),
            reservation_price=float(data.get("reservation_price", 0.0)),
            metadata=dict(data.get("metadata", {})),
        )


@dataclass(frozen=True)
class RefinerOffer:
    """One refiner's supply offer (supply side)."""

    refiner_id: str
    name: str
    price_per_unit: float      # ask price per unit
    available_units: float     # capacity offered
    terms_compliant: bool      # accepts federation governance terms (transparency, no-coercion)
    metadata: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "RefinerOffer":
        return cls(
            refiner_id=str(data["refiner_id"]),
            name=str(data.get("name", "")),
            price_per_unit=float(data.get("price_per_unit", 0.0)),
            available_units=float(data.get("available_units", 0.0)),
            terms_compliant=bool(data.get("terms_compliant", False)),
            metadata=dict(data.get("metadata", {})),
        )


@dataclass(frozen=True)
class FederationPolicy:
    price_ceiling: float = 100.0          # bloc reservation price; refiner must be <= this (L1)
    require_terms_compliance: bool = True  # refiner must accept governance terms to win volume
    min_set_fill_rate: float = 0.9        # terms_set/held iff demand met on bloc terms >= this
    guarantee_requires_dues: bool = True   # only dues-payers get guaranteed allocation (L9)
    allocation: str = GREEDY               # GREEDY | POOLED

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "FederationPolicy":
        return cls(
            price_ceiling=float(data.get("price_ceiling", 100.0)),
            require_terms_compliance=bool(data.get("require_terms_compliance", True)),
            min_set_fill_rate=float(data.get("min_set_fill_rate", 0.9)),
            guarantee_requires_dues=bool(data.get("guarantee_requires_dues", True)),
            allocation=str(data.get("allocation", GREEDY)),
        )


@dataclass(frozen=True)
class ValidationIssue:
    code: str
    severity: str  # "error" | "warning" | "info"
    message: str
    ref_id: str | None = None  # member_id or refiner_id

    def to_dict(self) -> dict[str, Any]:
        return {"code": self.code, "severity": self.severity, "message": self.message, "ref_id": self.ref_id}


@dataclass(frozen=True)
class Allocation:
    """One member draws units from a refiner at the refiner's price (on bloc terms)."""

    refiner_id: str
    units: float
    price_per_unit: float

    @property
    def cost(self) -> float:
        return self.units * self.price_per_unit

    def to_dict(self) -> dict[str, Any]:
        return {
            "refiner_id": self.refiner_id,
            "units": round(self.units, 4),
            "price_per_unit": round(self.price_per_unit, 6),
            "cost": round(self.cost, 4),
        }


@dataclass(frozen=True)
class MemberFinding:
    """The allocation outcome for one member."""

    member_id: str
    status: str               # SECURED | SUBSTITUTED | SHORTED
    demand_units: float
    allocated_units: float    # from refiners on bloc terms
    substituted_units: float  # covered magnet-free via redesign capacity (L17)
    unmet_units: float        # residual demand left coerced
    cost: float               # total allocation cost
    guaranteed: bool          # dues-payer in the guaranteed pool
    allocations: list[Allocation]
    reasons: list[str]

    def to_dict(self) -> dict[str, Any]:
        return {
            "member_id": self.member_id,
            "status": self.status,
            "demand_units": round(self.demand_units, 4),
            "allocated_units": round(self.allocated_units, 4),
            "substituted_units": round(self.substituted_units, 4),
            "unmet_units": round(self.unmet_units, 4),
            "cost": round(self.cost, 4),
            "guaranteed": self.guaranteed,
            "allocations": [a.to_dict() for a in self.allocations],
            "reasons": self.reasons,
        }


@dataclass(frozen=True)
class FederationPosture:
    verdict: str               # TERMS_SET | HELD_BY_SUBSTITUTION | COERCED
    member_count: int
    refiner_count: int
    acceptable_refiner_count: int   # refiners that met the bloc's terms (L1)
    secured_count: int
    substituted_count: int
    shorted_count: int
    total_demand: float
    total_allocated: float     # from refiners on bloc terms
    total_substituted: float   # via redesign (L17)
    total_unmet: float
    leverage_index: float      # (allocated + substituted) / demand — demand met on bloc terms
    total_cost: float
    avg_price_per_unit: float  # cost / allocated (0 if none)

    def to_dict(self) -> dict[str, Any]:
        return {
            "verdict": self.verdict,
            "member_count": self.member_count,
            "refiner_count": self.refiner_count,
            "acceptable_refiner_count": self.acceptable_refiner_count,
            "secured_count": self.secured_count,
            "substituted_count": self.substituted_count,
            "shorted_count": self.shorted_count,
            "total_demand": round(self.total_demand, 4),
            "total_allocated": round(self.total_allocated, 4),
            "total_substituted": round(self.total_substituted, 4),
            "total_unmet": round(self.total_unmet, 4),
            "leverage_index": round(self.leverage_index, 6),
            "total_cost": round(self.total_cost, 4),
            "avg_price_per_unit": round(self.avg_price_per_unit, 6),
        }


@dataclass(frozen=True)
class RefinerScreening:
    """Why a refiner was or was not admitted on the bloc's terms (L1), and what it won."""

    refiner_id: str
    accepted: bool
    reasons: list[str]        # non_compliant | above_ceiling
    awarded_units: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "refiner_id": self.refiner_id,
            "accepted": self.accepted,
            "reasons": self.reasons,
            "awarded_units": round(self.awarded_units, 4),
        }


@dataclass(frozen=True)
class EvidenceItem:
    member_id: str
    detail: str
    source: str

    def to_dict(self) -> dict[str, Any]:
        return {"member_id": self.member_id, "detail": self.detail, "source": self.source}
