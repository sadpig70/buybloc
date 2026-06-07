"""BuyBloc: buyers set the terms — a demand-side magnet cartel (IDEA-012).

Processors hold coercive leverage over buyers. BuyBloc reverses it with three lens moves
(`L1_DirectionReversal → L9_ScaleShift → L17_ConstraintSubstitute`): reverse the leverage
so a buyer-side federation, not the processor, sets supply terms; scale from single OEMs
to a thousand-firm continental buying bloc whose dues-paying members get guaranteed
allocation; and substitute the binding constraint from processing capacity to
design-substitution capacity, so members route around coercion with magnet-free redesign.
A refiner wins volume only by meeting the bloc's reservation terms; whatever no acceptable
refiner can supply is covered by redesign capacity, and only the residual is coerced.

Given a batch of members (demand, dues, redesign capacity, reservation price), refiner
offers (price, capacity, terms compliance), and a federation policy, BuyBloc
deterministically aggregates demand, screens refiners against the bloc's terms, allocates
guaranteed supply cheapest-first to dues-payers then residual to others, covers shortfalls
with redesign, and aggregates to a verdict (`terms_set` / `held_by_substitution` /
`coerced`), with an auditable evidence trail.

It produces an allocation plan and a leverage posture under a declared policy, not a
binding supply contract, a price-fixing agreement, an antitrust clearance, or a settlement
of funds. It aggregates, screens, allocates, and flags; it does not reserve supply or move
money.
"""

from __future__ import annotations

__version__ = "0.1.0"

__all__ = ["__version__"]
