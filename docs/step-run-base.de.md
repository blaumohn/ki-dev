# Laufbasis vor der Schreibübergabe

Beim Ablauf `implement_review` wird die Laufbasis vor dem ersten
Schreib-Turn erfasst. Sie umfasst den Git-Commit und, in einem
Beads-Projekt, die Dolt-Referenz. Vorläufe vergleichen das kumulierte
Ergebnis mit dieser Grenze. Ein Commit des Workers verschiebt sie
nicht.

Ein `PackageRunner` erfasst fehlende deklarierte Eingaben beim Start
über den Ops-Katalog und speichert sie vor der ersten Übergabe in
seinen Laufdaten. `resume` verwendet die gespeicherten Eingaben.
Eine ausdrücklich mitgegebene Laufbasis hat Vorrang.

Bei manuellen, getrennten `step`-Aufrufen beginnt der Lauf mit:

```sh
ki-dev -f implement_review step projekt-42 implement
```

Diese erste Schreibübergabe legt die Basis außerhalb des Repositories
unter `XDG_STATE_HOME/ki-dev/runs/<repo>/manual-baselines/` ab. Ohne
`XDG_STATE_HOME` gilt `~/.local/state`. Der Schlüssel enthält das
Arbeitsverzeichnis und den Bead, sodass Worktrees getrennt bleiben.
Die spätere Antwort kann weiterhin `{}` lauten:

```sh
ki-dev -f implement_review step projekt-42 implement \
  implement=done.json
```

Die Antwort nutzt die zuvor erfasste Grenze auch dann, wenn der Worker
sein Ergebnis bereits committet hat. Ein neuer Aufruf der ersten
Schreibübergabe ohne Antwort beginnt mit einer neuen Basis. Position,
Antworten und Vorlaufberichte bleiben Eingaben des jeweiligen Aufrufs;
die Basisdatei ersetzt keinen Ausführer-Lauf.

Ohne vorherige Schreibübergabe oder mitgebrachte Laufbasis kann ein
manueller Aufruf nur den aktuellen HEAD als Basis erfassen. Bereits
vor diesem Aufruf committierte Ergebnisse lassen sich dann keinem
Lauf zuordnen. Deshalb beginnt ein manueller Lauf mit der Übergabe
vor dem Schreiben.
