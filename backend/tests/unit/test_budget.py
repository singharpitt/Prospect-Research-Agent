"""The brief spend ledger."""

from __future__ import annotations

import pytest

from app.core.budget import BudgetExceeded, BudgetLedger


def test_zero_cap_allows_free_but_not_paid():
    ledger = BudgetLedger(0)
    assert ledger.charge(0) == 0.0  # free path always allowed
    assert ledger.can_afford(0) is True
    assert ledger.can_afford(0.01) is False
    with pytest.raises(BudgetExceeded):
        ledger.charge(0.01)


def test_cap_is_spent_down():
    ledger = BudgetLedger(5)
    ledger.charge(3)
    assert ledger.spent == 3
    assert ledger.remaining == 2
    assert ledger.can_afford(2) is True
    assert ledger.can_afford(3) is False
    with pytest.raises(BudgetExceeded):
        ledger.charge(3)
    # The failed charge changed nothing.
    assert ledger.spent == 3


def test_negative_cap_is_treated_as_zero():
    ledger = BudgetLedger(-10)
    assert ledger.cap == 0.0
    assert ledger.can_afford(1) is False
