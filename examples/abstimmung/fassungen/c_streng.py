"""Lesart C: wie A, weist aber negative Beträge und Raten mit 0 Cent ab."""


def split_amount(total_cents, parts):
    if parts < 1:
        raise ValueError("parts must be at least 1")
    if total_cents < 0:
        raise ValueError("total_cents must not be negative")
    if 0 < total_cents < parts:
        raise ValueError("more parts than cents")
    base, rest = divmod(total_cents, parts)
    return [base + (1 if i < rest else 0) for i in range(parts)]
