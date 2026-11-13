[← Vertiefung](vertiefung.de.md)

# Entwurfsentscheidung

**Prüfung und Folgeschritt werden getrennt entschieden.** Ein Modell
beurteilt das Arbeitsergebnis; ki-dev prüft das Antwortformat und wendet
die festgelegten Übergänge und Rundengrenzen an. Das zeigt die
[`fix`-Schleife](vertiefung.de.md#ablaufregeln).

Drei Arbeiten stützen diese Bauweise:

- [MAST](https://arxiv.org/html/2503.13657v3) beschreibt unter anderem
  vorzeitigen Abschluss und fehlende oder falsche Prüfung in
  Mehr-Agenten-Systemen. ki-dev macht Review und Korrektur zu
  ausdrücklichen Schritten des Ablaufs.
- [Anthropics Workflow-Ansatz](https://www.anthropic.com/engineering/building-effective-agents)
  ordnet feste Codepfade und Modellarbeit ähnlich zu. In ki-dev steht der
  Pfad in TOML. Für die Wahl des nächsten Schritts fällt so kein eigener
  Modellaufruf an.
- [ImpossibleBench](https://arxiv.org/abs/2510.20270) (ICLR 2026) zeigt,
  dass Coding-Agenten widersprüchliche Tests oft per Abkürzung grün
  machen, seltener, wenn sie an einen Menschen abgeben dürfen, und dass
  modellbasierte Prüfer solche Abkürzungen bei kleinen Aufgaben
  verlässlicher finden als bei großen. In ki-dev entsprechen dem
  Test-Tor, Halt mit `decision` und das Review in eigener Sitzung.

Die Arbeiten begründen die Bauweise. Wie stark sie in ki-dev wirkt und
was sie an Tokens kostet, misst die
[Wirksamkeitsmessung](wirksamkeitsmessung.de.md) (Plan).
