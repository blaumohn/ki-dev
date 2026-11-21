# Sitzungen und Abschluss

[Zur Übersicht](ausfuehrer.de.md)

## Kompakte Sitzungsübergabe statt unbegrenztem Resume

Je Rolle gibt es eine Sitzung: genannt im Profil oder beim ersten Aufruf
von ki-dev angelegt (siehe Profil oben). ki-dev rotiert sie nicht
selbst; das wäre ein eigenständiger Mechanismus, den dieses Design
nicht vorsieht.

Stattdessen schreibt jede Pause (`paused_interactive`) und jeder Halt in
`waiting_decision` unter `<run>/handoff/` eine kompakte, auftragsgebundene
Übergabe. Anlässe sind Verbrauchsgrenze, Kontextvorprüfung, Stillstand,
Agentenfehler, erschöpfte Protokoll-/Prozessversuche und das
Reviewer-Urteil `ESCALATE`/`NEEDS_DECISION`. Die Übergabe enthält:

- Auftrag und Abnahmekriterien,
- maßgebliche Quellen,
- die noch offene bzw. bereits abgelöste `requirement_ref`,
- die bisher verworfenen Korrekturversuche (Runde, Referenz, Begründung;
  kein Bau-/Review-Transkript),
- den bisher belegten Verbrauch.

Ein Mensch entnimmt der jüngsten Datei genau das, was eine frisch
vorbereitete Rollensitzung braucht, statt den wachsenden Sitzungsverlauf
per `--resume` unbegrenzt fortzusetzen. Rollentrennung, Provenienz und die
bestehende Verbrauchsbilanz bleiben dabei erhalten; ein Sitzungswechsel
ist kein Budgetreset (siehe "Eskalation bei Stillstand").

## Eskalation bei Stillstand

Fortschritt heißt: eine andere oder gelöste `requirement_ref` (siehe
"Auftragsbindung für CHANGES"), nicht mehr Diff-Zeilen, mehr grüne
Tests oder dieselbe geänderte Datei.

- **Halt:** Bindet der Reviewer `max_stagnant_changes` CHANGES in Folge an
  dieselbe Referenz, hält der Lauf vor dem nächsten Bauaufruf an,
  unabhängig davon, ob jeder einzelne Befund für sich reparierbar wirkt.
- **Meldung:** Sie nennt Referenz, Anzahl der Wiederholungen und den bisher
  aus `calls/` belegten Verbrauch.
- **Zählung:** Die Serie wird bei jeder Prüfung aus den persistierten
  Review-Nachrichten neu berechnet; ein Neustart, Sitzungswechsel oder
  eine Antwort setzt sie nicht zurück.
- **Nach der Klärung** (`ki-dev -f implement resume --answer ...`): Derselbe
  Reviewer prüft dieselbe Runde erneut, statt automatisch denselben
  unveränderten Reparaturansatz erneut zu bauen; Verbrauchsgrenzen bleiben
  dabei wirksam.

Eine Wiederaufnahme braucht eine ausdrückliche Antwort. Sie hebt
Verbrauchsgrenzen nicht auf. Ein begonnenes, nicht bilanziertes Ergebnis
bleibt ungeklärt.

Beim Abgleich einer solchen `uncertain`-Operation muss
`--reconcile-result` neben dem fachlichen Artefakt auch `usage` enthalten:

- `input_tokens`, `output_tokens`, `cache_read_input_tokens` und
  `cache_creation_input_tokens`,
- bei Claude zusätzlich `cost_usd`.

Werte müssen aus dem tatsächlichen Aufruf stammen. Altläufe ohne Bilanz
erhalten keinen automatischen neuen Agentenaufruf. Ein textuelles „weiter“
ersetzt weder diesen Nachweis noch eine Neuplanung mit kleinerem Auftrag
und vorbereiteter frischer Sitzung.

Was die laufbezogene Bilanz abdeckt:

- **Schrittgrenzen:** Die Lauf-Token-/Kostensumme wird an
  CLI-Schrittgrenzen geprüft und kann durch den gerade laufenden Aufruf
  überschritten werden.
- **Claude:** hat zusätzlich die nativen Grenzen innerhalb dieses Aufrufs;
  auch diese sind keine Reservierung eines exakten Aboanteils.
- **Codex:** Hier werden keine nativen Turn-/USD-Grenzen behauptet. Seine
  Aufrufe werden zeitlich begrenzt und anschließend bilanziert.
- **Nicht Teil der Bilanz:** andere Läufe oder manuelle Sitzungen desselben
  Kontos.

Die laufbezogene Bilanz erfasst den Verbrauch anhand der tatsächlichen
Agentenaufrufe und wird an CLI-Schrittgrenzen geprüft.

## Geprüfter Abschluss

`PASS` ist noch kein Erfolg. Der Abschluss läuft in vier Schritten:

1. Der Ausführer bindet `PASS` an den exakten, zuletzt geprüften Commit
   sowie dessen Baum-ID.
2. Er erzeugt einen kompakten Commit mit dem Laufbasiscommit als Parent und
   exakt demselben Baum.
3. Er führt im Ziel-Worktree `git merge --ff-only` aus, aber nur, wenn
   Quell- und Zielarbeitsbaum sauber sind, der geprüfte Commit noch
   unverändert ist, der Zielbranch noch auf der Laufbasis steht und beide
   Baum-IDs identisch sind.
4. Erst die erneute Prüfung des integrierten Commit und Baums ergibt
   `passed` / `PASSED`.

Alle vier Abschlussoperationen besitzen unveränderliche Artefakte. Nach einem
Prozessabbruch genügt daher:

```bash
ki-dev -f implement resume run-42
```

Eine bereits nachgewiesene Integration wird dabei nicht wiederholt. Ein
negatives Drift-Gate pausiert; nachdem die äußere Ursache behoben wurde, wird
dieselbe Phase mit einer gebundenen Bedienerantwort erneut geprüft:

```bash
ki-dev -f implement resume run-42 --answer "Zielstand extern geprüft und korrigiert"
```

### Autorenidentität des integrierten Commits

Autor und Committer sind die Identität des Zielrepos (`git config
user.name`/`user.email` oder `GIT_AUTHOR_*`), eingefroren beim Start der
Finalisierung. Der Start (vor dem ersten Agentenaufruf) und das Einfrieren
weisen zurück: leere Werte, `=` als Name oder E-Mail, E-Mail ohne `@` sowie
die Platzhalter `ki-dev@example.invalid` und `agent@ki-dev-ablauf.invalid`.
Die Meldung nennt die Abhilfe (`git config user.name "Vorname Name"`,
`git config user.email …` oder `GIT_AUTHOR_*` setzen). Testadressen wie
`test@example.invalid` bleiben gültig. Vor `commit-tree` wird die
eingefrorene Identität erneut geprüft; ein Altlauf mit eingefrorenem `=`
hält dort an, ohne Commit und ohne Änderung des Ziel-Refs. Ki-dev
schreibt keine Git-Konfiguration und codiert keine Identität.

Befund zur Ursache von `= <=>` (ki-dev-ablauf-uqib): `git config user.name
= "Vorname Name"` setzt `user.name` auf `=`; der eigentliche Wert wird als
value-pattern gelesen und bleibt wirkungslos (belegt in einem Wegwerf-Repo,
Exitcode 0). Ebenso `git config user.email = ADRESSE`. Im Repo gibt es
keinen Aufruf, der so schreibt: `git config`-Aufrufe in `src/`, `scripts/`,
`readme-scripts/`, `Makefile`, `docker/` setzen nur `ki-dev.beadsJournal`
und im Journal-Repo die gelesene Identität
(`beads_journal/journal.py`); `docker/agent/entrypoint.sh` setzt nur Dolt-
Werte. Die Herkunft des fehlerhaften Aufrufs ist deshalb ein manueller
oder externer Aufruf, nicht belegt. `ki-dev@example.invalid` stammt aus
`GIT_AUTHOR_EMAIL`/`GIT_COMMITTER_EMAIL` in `finalize_history` (Commit
a67cb6e), entfernt in b981025 zugunsten der Zielidentität;
`agent@ki-dev-ablauf.invalid` ist der Dolt-Standard in `compose.yaml` und
`docker/agent/entrypoint.sh`.

## Git- und Beads-/Dolt-Grenze

Ein Git-Worktree isoliert nur Git-Dateistand und Branch, nicht automatisch die
von `bd` verwendete Dolt-Datenbank. Der kleine Go-live-Schnitt unterstützt
deshalb ausschließlich `data_mode: "file_proposal"`:

- **Erlaubt:** Der Agent darf einen dateibasierten Änderungsvorschlag
  erzeugen.
- **Unverändert:** Die Beads-/Dolt-Referenz muss von der Laufbasis bis über
  die Integration unverändert bleiben, außer der Mensch bestätigt den Stand
  (`--accept-beads`). Weicht sie beim Einfrieren ab, hält der Lauf
  mit `stopped` am Freeze. Die Meldung nennt den aktuellen Hash für
  `resume RUN --accept-beads HASH`. Die Bestätigung setzt die
  Finalisierung fort; bei geändertem Lauf-Bead folgen zuerst erneut
  Vorlauf und Review.
- **Abgewiesen:** Direkte Beads-Schreibwirkungen von Agenten oder
  `data_mode: "beads_direct"`. Sie dürfen erst unterstützt werden, wenn ein
  eigener isolierter, versionierter DB-Arbeitsstand samt geprüftem Delta und
  kontrollierter Übernahme vorhanden ist.

`.beads/issues.jsonl` ist dabei nur Export, nie DB-Wahrheit.

## Begrenzte Review-Projektion

`project_review_context` (`review_context.py`) begrenzt, was der Reviewer je
Runde tatsächlich sieht -- `projection_limits` (siehe oben) je Datei und
insgesamt, unabhängig davon, wie groß Delta oder Laufhistorie wirklich sind:

- Laufzeit-/Cache-/interne Dolt-Pfade (`.ki-dev`, `.beads/*` außer
  `issues.jsonl`, `.venv`, `__pycache__`, `.pytest_cache`, `.ruff_cache`,
  `.hypothesis`, `.loope`) werden nie als Diff-Inhalt übergeben, beliebig
  tief verschachtelt.
- Binärdateien erscheinen nur als Pfad, Änderungsart und Git-Blob-Referenz
  (`index=<a>..<b>` aus dem Diff, falls vorhanden), nie als Binärpatch/Base64.
- Generierte Lockfiles (`package-lock.json`, `yarn.lock`, `poetry.lock`,
  `Cargo.lock`, `go.sum`, ...) erscheinen zunächst nur als Zeilen-Statistik;
  volle Details kommen ausschließlich per gezieltem Nachladen
  (`preferred_paths`, s. u.).
- Jede Auslassung (Laufzeitpfad, Binärinhalt, Lockfile-Zusammenfassung,
  Zeilen-/Byte-/Gesamtgrenze) wird als `OMITTED [<referenz>] reason=<grund>`
  festgehalten; die Projektion behauptet nie stillschweigend Vollständigkeit.
- Auch ein einzelner, sehr großer JSON-Einzeiler fällt unter die
  Byte-Grenze je Datei, unabhängig von der Zeilenzahl.

`preferred_paths` ist der einzige Nachlademechanismus:

- Nur Pfade des aktuellen Schrittdeltas sind zulässig.
- Sie werden zuerst einsortiert und umgehen für Lockfiles die
  Zusammenfassung, ohne Datei- oder Gesamtgrenzen zu lockern.

Ein abschließender Review sieht sowohl den Schrittdelta als auch den
kumulierten Laufdelta seit Laufbeginn. Reicht der Nachweis wegen
Begrenzung nicht aus, ist gezieltes Nachladen oder ein Stopp angezeigt,
kein unbegründetes PASS.
