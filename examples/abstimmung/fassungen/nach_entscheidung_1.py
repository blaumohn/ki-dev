"""Nach der Entscheidung (vorgang-nach-entscheidung.toml), erste Schreibweise."""


def split_amount(total_cents, parts):
    if parts < 1:
        raise ValueError("parts must be at least 1")
    sign = -1 if total_cents < 0 else 1
    base, rest = divmod(abs(total_cents), parts)
    return [sign * (base + (1 if i < rest else 0)) for i in range(parts)]
