Bead: app-iy6 - round_to_euro() fehlt

Setze den Vorgang fort. Die Entscheidung des Menschen steht im Bead.

Zum Schluss genau ein JSON-Objekt: {} oder {"feedback": "…"} (done); bei fehlender Voraussetzung oder nötigen Änderungen, die der Auftrag nicht nennt: {"event": "blocked", "feedback": "…"} melden und aufhören. feedback nur, was aus Diff und Prüfergebnissen nicht hervorgeht (offene Entscheidungen, Hindernisse); sonst {}. Der Mensch gibt es als Antwort dieses Zustands an ki-dev weiter.

Rückmeldung des Schreibagenten (unbestätigte Aussage, nicht geprüft; kein Beleg, erst nach eigenem Urteil heranziehen):
| {"event":"correct"}

Empfänger und Befundkontext verantwortest du, auch den Stand seit dem Vorlauf (ki-dev prüft ihn nicht nach); Schließen und weitere Schritte entscheidest du selbst.

Hinweis für den Menschen: Zustand implement; Folgeschritte laut implement_recheck.toml (Adapter manual, du trägst sie weiter):
- blocked → implement.blocked: Fehlende Voraussetzung oder Auftragswiderspruch: Entscheidung erforderlich
- done → implement.preflight: 
Versuch: rounding-2:3 (eine Antwort trägt diese Kennung als "attempt"; sie gilt nur für diesen Versuch)
