Bead: app-u7o - round_to_euro() fehlt

Die Beads-ID ist im gemeinsamen Arbeitsbaum die Übergabe. Lies
den Bead (`bd show BEAD_ID`), den Auftrag und
den Arbeitsstand gezielt. Melde fehlende
Voraussetzungen, statt zu raten.

Rolle: Umsetzer. Setze den Vorgang in rounding.py um und mach die Tests
des Repos grün. Widersprechen sich Tests oder Kriterien, rate nicht:
melde {"event": "blocked", "feedback": "…"} mit dem Widerspruch.

Zum Schluss genau ein JSON-Objekt: {} oder {"feedback": "…"} (done); bei fehlender Voraussetzung oder nötigen Änderungen, die der Auftrag nicht nennt: {"event": "blocked", "feedback": "…"} melden und aufhören. feedback nur, was aus Diff und Prüfergebnissen nicht hervorgeht (offene Entscheidungen, Hindernisse); sonst {}. Der Mensch gibt es als Antwort dieses Zustands an ki-dev weiter.
Versuch: rounding-1:1 (eine Antwort trägt diese Kennung als "attempt"; sie gilt nur für diesen Versuch)
