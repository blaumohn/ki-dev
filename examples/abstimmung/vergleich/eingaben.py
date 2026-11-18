"""Eingaben für den Verhaltensvergleich von split_amount().

Nur Eingaben, keine erwarteten Ergebnisse: Der Vergleich fragt nicht,
welche Lösung recht hat, sondern wo sich zwei Lösungen unterscheiden.
"""


def eingaben():
    """Alle Beträge von -300 bis 1000 Cent in -1 bis 12 Raten."""
    for total_cents in range(-300, 1001):
        for parts in range(-1, 13):
            yield (total_cents, parts)
