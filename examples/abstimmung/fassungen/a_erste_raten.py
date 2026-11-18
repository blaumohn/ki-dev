"""Lesart A: Die übrigen Cent gehen an die ersten Raten; negative Beträge
werden nicht eigens behandelt."""


def split_amount(total_cents, parts):
    if parts < 1:
        raise ValueError("parts must be at least 1")
    base, rest = divmod(total_cents, parts)
    return [base + (1 if i < rest else 0) for i in range(parts)]
