"""Nach der Entscheidung, zweite Schreibweise: anderer Code, gleiches Verhalten."""


def split_amount(total_cents, parts):
    if parts < 1:
        raise ValueError("parts must be at least 1")
    if total_cents < 0:
        return [-cents for cents in split_amount(-total_cents, parts)]
    amounts = [total_cents // parts] * parts
    for i in range(total_cents % parts):
        amounts[i] += 1
    return amounts
