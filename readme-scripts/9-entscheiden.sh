# Weiter in `app-work`. Lies mit `ki-dev -f implement history version-fix`
# den Haltgrund. Bei `blocked` kannst du direkt entscheiden. Hat ein
# `fix` des Prüfers nach ausgeschöpften Korrekturrunden zur Eskalation
# geführt, gib den Halt zuerst frei mit
# `ki-dev -f implement resume version-fix --answer '{"event":"answer"}'`.
# Danach wartet der Lauf auf deine Entscheidung. Bei einem anderen
# Halt zeigt `ki-dev -f implement status version-fix` die Fortsetzung.
#
# Der Block unten setzt die Entscheidung aus der Aufnahme um: Der
# Test soll das neue Verhalten prüfen, also wird Kriterium 2 neu
# gefasst und der Lauf mit `correct` fortgesetzt. Führe den Block aus,
# wenn du diese Änderung erlaubst und der Lauf auf die Entscheidung wartet.
#
# ```bash
ki-dev -f implement history version-fix  # warum der Lauf hält
bd update "$BEAD" --acceptance "1. is_newer('1.10.0', '1.9.0') is True
2. the second assert in tests.py pins the old behaviour;
it becomes assert is_newer('1.10.0', '1.9.0'); no other test is added or changed
3. [error] not applicable: versions here are always well-formed"
ki-dev -f implement resume version-fix || true  # startet nichts, zeigt das Beads-Diff
STAND=$(bd vc status --json | sed -n 's/.*"commit": "\(.*\)".*/\1/p')
ki-dev -f implement resume version-fix --accept-beads "$STAND" --answer '{"event":"correct","decision_text":"criterion 2 rewritten: the test checks the new behaviour"}'
# ```
#
# - Weicht der Beads-Stand von der Laufbasis ab, startet `resume` keinen
#   Agenten, zeigt das Diff und wartet auf deine Bestätigung genau dieses
#   Stands. Der Stand steht auch in der Ausgabe.
# - `resume` liest den geänderten Bead neu. Das Ereignis `correct`
#   führt zu `worker`; die Übergabe nennt den `decision_text` als
#   Entscheidung des Menschen. Was dauerhaft gilt, steht in den
#   Kriterien; Tests und `review` prüfen danach das Ergebnis daran.
