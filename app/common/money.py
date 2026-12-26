"""Money helpers.

All amounts are integers in the currency's minor unit (for USD: cents). Floats are never
used for money. Rates are stored in basis points (1 bp = 0.01%).
"""

from __future__ import annotations

ZERO_DECIMAL_CURRENCIES = {"jpy", "krw", "vnd", "clp", "isk", "ugx", "xaf", "xof"}


def apply_basis_points(amount: int, basis_points: int) -> int:
    """Return amount * bp / 10000 rounded half-up, using integer arithmetic only."""
    if amount < 0 or basis_points < 0:
        raise ValueError("amount and basis_points must be non-negative")
    return (amount * basis_points + 5000) // 10000


def format_amount(amount: int, currency: str) -> str:
    currency = currency.lower()
    if currency in ZERO_DECIMAL_CURRENCIES:
        return f"{amount} {currency.upper()}"
    return f"{amount // 100}.{amount % 100:02d} {currency.upper()}"
