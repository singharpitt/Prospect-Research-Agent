"""A tiny spend ledger for a brief run.

The product constraint is ₹0 recurring spend, so the default budget cap is 0
and the ledger's job is to make that real: any charge above the remaining
budget is refused before the paid call is made, not after. A cap of 0 means
"free paths only" — a zero-cost charge still passes, a positive one does not.

The ledger is deliberately in-memory and per-run. It is not a billing system;
it is a guardrail that keeps a misconfigured or runaway brief from spending
money the operator did not agree to.
"""

from __future__ import annotations


class BudgetExceeded(Exception):
    """Raised when a charge would push spend past the cap."""

    def __init__(self, spent: float, charge: float, cap: float) -> None:
        self.spent = spent
        self.charge = charge
        self.cap = cap
        super().__init__(
            f"budget exceeded: {spent:.2f} + {charge:.2f} > cap {cap:.2f}"
        )


class BudgetLedger:
    """Tracks spend against a cap, refusing charges that would exceed it."""

    def __init__(self, cap: float) -> None:
        # A negative cap is meaningless; treat it as zero (free only).
        self.cap = max(0.0, float(cap))
        self.spent = 0.0

    @property
    def remaining(self) -> float:
        return max(0.0, self.cap - self.spent)

    def can_afford(self, amount: float) -> bool:
        return self.spent + max(0.0, amount) <= self.cap + 1e-9

    def charge(self, amount: float) -> float:
        """Record a charge, or raise BudgetExceeded if it does not fit.

        A zero (or negative) charge always succeeds and moves nothing, so free
        operations work regardless of the cap.
        """
        amount = float(amount)
        if amount <= 0:
            return self.spent
        if not self.can_afford(amount):
            raise BudgetExceeded(self.spent, amount, self.cap)
        self.spent += amount
        return self.spent
