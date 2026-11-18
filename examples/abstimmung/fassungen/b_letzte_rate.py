"""Lesart B: Alle Raten gleich, die letzte gleicht den Rest aus."""


def split_amount(total_cents, parts):
    if parts < 1:
        raise ValueError("parts must be at least 1")
    base = total_cents // parts
    return [base] * (parts - 1) + [total_cents - base * (parts - 1)]
