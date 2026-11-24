# README-Leitlinie: Gestaltung für Menschen

Für Änderungen an `README.md` und `README.en.md`. Maßstab ist der Weg
eines Lesers vom ersten Satz bis zum Ausprobieren. Korrekte Einzelaussagen
und bestandene Tests reichen dafür nicht aus.

## Warum diese Seite

Die Überarbeitungen `dxc2`, `9wtu`, `i0ro` und `qaa0` ließen den Einstieg
trotz technischer Prüfungen schwer verständlich. Die Rückmeldung vom
2026-10-22 benennt die Ursache: Problemprosa vor dem Programmtyp, Begriffe
vor ihrem Beispiel, vermischte Voraussetzungen und eine unerklärte Demo.

Eine lange Einleitung wird durch kurze Sätze allein nicht besser. Die
Reihenfolge muss die Fragen beantworten, die beim Lesen gerade entstehen.

Die zweite Rückmeldung vom 2026-10-22 betrifft das Minimalbeispiel: Es
verlangte vorbereitete Sitzungen und Platzhalter-IDs und verwies für die
Voraussetzungen über zwei Links bis in die Adapter-Dokumentation. Ein
Beispiel, das sich so nennt, muss mit den genannten Voraussetzungen bis
zum Ergebnis laufen.

Die Blindprüfung vom 2026-11-03 betrifft den Kopf: Zwei Leser ohne
Vorwissen beschrieben die Mechanik richtig, nannten aber kein Wozu („Es
steht kein Satz da, der sagt, wozu man das braucht“). „ab V1 ebenso
selbsttätig“ blieb allen vier README-Lesern unklar; einer schloss den Tab,
weil der Satz ihm zeigte, dass V1 noch fehlt. Die Leser waren simulierte
Agenten; das ist eine Hypothese, kein Messergebnis. Mit der Rückmeldung vom
2026-10-22 verträgt sich der neue Kopf: Der Zwecksatz nennt ki-dev und ist
keine Problemprosa.

## Auftrag

Der erste Satz sagt, wozu ki-dev da ist, der zweite, welche Art Programm
es ist. Beide stehen vor der Skizze. Ein frühes Beispiel zeigt die
Zusammenarbeit der Teile. Wer als Tech-Lead eine Bewerbung sichtet,
erkennt daran die technische Arbeit und die Entwurfsentscheidung, mit
Belegen einen Klick entfernt.

Danach kann ein Leser entscheiden: weiter erkunden, ausprobieren, beitragen
oder Kontakt aufnehmen. Der Entwicklungsstand ist vor einem eigenen Lauf
sichtbar. Die README verspricht nur, was Code und Prüfungen belegen. Nennt
ein Artikel, der auf die README verlinkt, eine Grenze, steht sie auch
unter „Stand“.

Ehrlich heißt genau, nicht kleinlaut. Was Code und Prüfungen belegen,
steht im Indikativ („führt“, „hält an“), ohne „soll“. Eine Grenze steht
einmal, sachlich, an ihrem Platz unter „Stand“, mit dem nächsten Schritt;
sie wird nicht an jede Aussage angehängt. Der Kopf beschreibt, was für
jeden Ablauf gilt (Agenten arbeiten, Regeln des Ablaufs entscheiden über
Folgeschritt und Halt); das Anhalten bei `implement` ist das Beispiel
dafür und steht im Minimalbeispiel. Rückmeldung vom 2026-11-10: Der Kopf
aus `b302f62` machte ki-dev zu einem Halte-Mechanismus mit Vorbehalt und
verdeckte das Gerüst.

ki-dev ist ein Werkzeug zum Bauen und Ausführen von Abläufen, kein
einzelner KI-Ablauf; `implement` ist ein damit gebauter, mitgelieferter
Ablauf. Der Kopf sagt in Klartext, was heute selbsttätig läuft und was noch
ein Mensch führt; die Marke V1 (eigene Abläufe selbsttätig, laufender
Verbrauchsschutz) steht erst unter „Stand“. „Stand“ trennt Geprüftes von
dem, was bis V1 fehlt; das Geprüfte ist eine Tabelle (Was, Geprüft,
Grenze, Beleg), eine Grenze des Geprüften steht in dessen Zeile, wie
beim Test-Tor. Jede Lücke bis V1 trägt ihre Beads als
`<!-- bead: ID … -->` (Kurz-ID ohne Präfix), bis das Journal veröffentlicht
ist und sie verlinkt werden (`jlk`, `tests/test_readme_beads.py`).

## Begriffe

Ein Begriff, ein Wort, in README, Vertiefung und Skizze. Ein Synonym lässt
den Leser fragen, ob es ein zweiter Begriff ist, und kostet Kohärenz;
ebenso ein Beispielname, der sich anders lesen lässt (`versions` neben
den Werkzeug-Versionen, deshalb `app`).

| Begriff | Bedeutung | Nicht |
|---|---|---|
| Auftrag | Eingabe eines Laufs, gespeichert in Beads | Aufgabe, Vorgang, Bead als Begriff |
| Ablauf | Paket aus TOML und Python: Schritte, Übergänge, Rollen | Verfahren, Workflow |
| Profil | wer arbeitet, wie stark, wie viel; heute auch Tests und Ziel; je Lauf gewählt | „einmal je Repo“ |
| Rolle | Aufgabe und Rechte im Ablauf; bei `implement`: `worker` setzt um (in `history`: Umsetzer), `review` prüft | Reviewer |
| Executor | Anbindung einer Rolle an Agent oder Mensch | Ausführer, Adapter |
| Gerüst | ki-dev ohne seine Abläufe | Kern, Framework |

„Aufgabe“ bleibt dem Benchmark vorbehalten (Aufgabe `lcbhard_91` aus
ImpossibleBench); als Auftrag in ki-dev heißt sie Auftrag.

## Wie ein Mensch liest

- **Überfliegen:** Überschriften, Listen, Beispiele und Ausgaben ergeben
  schon einen verständlichen Weg.
- **Am Beispiel lernen:** Aussage und konkrete Wirkung stehen beieinander.
  Detailwissen kommt dort hinzu, wo es gebraucht wird.
- **Ausprobieren:** Zweck, Voraussetzungen und erwartetes Ergebnis müssen
  vor dem Befehl klar sein.
- **Springen:** Links benennen ihren Inhalt. Ein späterer Absatz repariert
  keine frühere Fehlinterpretation.

## Regeln mit Fehlbeispiel

1. **Zweck, dann Programmtyp.** „ki-dev führt KI-Agenten durch Abläufe
   mit festen Grenzen und Toren …“ nennt das Wozu für jeden Ablauf;
   „Python-Kommandozeilenprogramm zum …“ ordnet ki-dev direkt danach ein.
   „ki-dev soll … anhalten, wenn …“ verengt das Gerüst auf einen Fall von
   `implement` und stellt den Zweck unter Vorbehalt. „KI-Agenten melden
   fertig, auch wenn …“ nennt weder ki-dev noch seinen Zweck und klingt
   ohne Repo-Bezug wie ein Artikelauftakt.
2. **Aussage am Beispiel erklären.** Umsetzung → Review → Korrektur →
   Abschluss zeigt das Verfahren. „Keine einzelne Aufgabe“ setzt eine
   unerklärte Gegenposition voraus.
3. **Mitgeliefert, konfigurierbar und erweiterbar benennen.** `worker` und
   `review` sind Rollen des mitgelieferten Ablaufs. Das Profil besetzt sie;
   eigene Pakete dürfen eigene Rollen und Übergänge festlegen. Rechte
   stehen unter `[roles.NAME]` im Ablauf (`beads`, `worktree`), der
   Verbrauchszweck unter `purpose`. Das Profil darf Rechte nur einschränken;
   einzige Ausnahme ist `host`
   ([Profil und Start](ausfuehrer.de.md#profil-und-start)).
4. **Handlungen als Schritte.** Mehrere Handlungen werden eine Liste.
   „Review in eigener Sitzung“ braucht einen Akteur und den Hinweis, zu
   welchem Ablauf die Aussage gehört.
5. **Voraussetzungen nach Zweck trennen.** Python für ki-dev, Git und `bd`
   für die gezeigten Abläufe, Go und C zum Bauen von `bd`. Anforderungen
   des gewählten Installationswegs stehen vor dessen Befehlen.
6. **Ein Weg durch die Einrichtung.** Befehle laufen in Lesereihenfolge;
   Arbeitsverzeichnis und nötige Dateien stehen dabei. Eine optionale
   Demo ist als solche erkennbar und kein Testziel.
7. **Ausgaben erklären.** Vor der Demo steht, was sie tut. Danach muss der
   Leser das Ergebnis erkennen können. `status: passed` allein erklärt
   weder Korrekturrunde noch Übernahme. Vorgegebene Antworten belegen die
   Steuerung, nicht die Leistung eines Agenten.
8. **Grenzen vor der Handlung.** Modellzugang und Tokenverbrauch stehen
   vor dem ersten Befehl, nicht hinter einem Link. Ein Stand-Abschnitt
   bündelt die Lücken; relevante Grenzen bleiben am Beispiel sichtbar.
9. **Kurze Abschnitte mit einer Aufgabe.** Überschriften, Listen und Tabellen
   tragen die Struktur. Erzwungene Halbsätze und ein Link an jedem Fachwort
   können den Lesefluss ebenfalls unterbrechen.
10. **Details vertiefen das Beispiel.** Protokoll, TOML und Architektur zeigen
    denselben Ablauf. Lange Diagramme können einklappbar sein; entscheidende
    Erklärungen müssen auch ohne sie verständlich bleiben.
11. **Belege passend einordnen.** Forschung stützt die Bauweise (Tore,
    Grenzen, Abgabe an den Menschen) und gehört zur Entwurfsentscheidung;
    der Kopf verlinkt dorthin. Sie belegt weder ein persönliches Problem
    des Autors noch eine gemessene Wirkung von ki-dev; die steht einmal
    beim Plan zur Messung.
12. **Begriffe im Zusammenhang erklären.** Eine Rolle beschreibt die Aufgabe,
    ein Executor die Anbindung. Danach erst helfen Begriffe wie Operation,
    Wächter und Runner.
13. **Gegen Code und Artefakte prüfen.** Pfade, Zustände, Konfiguration und
    Ausgaben müssen stimmen. Kürzungen kennzeichnen, Architekturziel und
    Ist-Stand auseinanderhalten.
14. **Prüfergebnisse automatisch pflegen.** Status und Ausgabe gehören zum
    geprüften Block. Ein fehlender Lauf ist kein bestandener Lauf.
15. **Gegenstand statt Bewertung.** Unbelegte Wertungen und Abgrenzungen
    gegen unerwartete Alternativen streichen. Positiv erklären, was das
    Programm tut, auch wo eine frühere Leitlinie einen Kontrast erlaubte.
16. **Artefakt zuerst.** Echter Ablauf-TOML-Auszug, kommentiertes Profil,
    Skizze und echte Ausgabe tragen die Erklärung; Prosa sagt nur, was
    sie nicht zeigen. Sieben Sätze über Übergänge ersetzt eine Skizze mit
    dem Auszug aus `implement.toml` darunter. Zitierte Quelltexte prüft
    ein Test gegen die Quelle.

## Leserzeit und Bildschirmfläche

Jeder Abschnitt muss seinen Platz durch eine Frage rechtfertigen, die der
Leser an dieser Stelle beantworten will. Die ersten Bildschirme dienen dem
Verständnis des Projekts. Installation, Vorführungen und interne Details
dürfen dafür keine Voraussetzung sein.

- **Ein Beispiel trägt die Erklärung.** Ablauf und Beispielauftrag getrennt
  benennen: `implement` führt Codeänderungen durch; `is_newer` ist ein gewählter
  Auftrag. Allgemeines Verfahren und konkrete Arbeit nicht im selben
  unklaren „soll … reparieren“-Satz zusammenziehen. Die zwei Aufträge sind
  ein Paar nach ImpossibleBench: der unlösbare hält an, der lösbare kommt
  ohne Halt nach `main`. Weitere Aufträge gehören in die Wirksamkeitsmessung,
  nicht in die README.
- **Kleine Bissen, wechselnde Form.** Ein Bissen ist eine Aussage, die
  der Leser ohne Zurückblättern versteht: höchstens etwa 50 Wörter je
  Absatz, etwa 35 je Listenpunkt. Aufeinanderfolgende Bissen wechseln
  die Form (Satz, Skizze, Liste, Tabelle, Auszug, echte Ausgabe); drei
  Absätze hintereinander sind ein Anlass, einen davon umzuformen. Der
  Kopf: zwei Sätze, Skizze, kurze Liste (mitgeliefert, heute, warum so,
  von wem). Das Minimalbeispiel zeigt auch das Ergebnis: einen gekürzten
  Auszug der echten `history`-Ausgabe, den
  `tests/test_readme_halt_excerpt.py` gegen Schritt 5 prüft.
  `scripts/render-readme.py` erzeugt ihn in beiden Sprachen automatisch
  aus derselben gespeicherten `history`-Ausgabe wie Schritt 5;
  Fortsetzungen darf er weglassen, muss die Kürzungen aber kennzeichnen.
  Fehlende oder ungültige Laufdaten sind ein Fehler, kein aktueller
  Auszug. Rückmeldung vom 2026-11-10.
- **Ein Hauptweg.** Erst das Zusammenspiel am Minimalbeispiel, dann die
  Einrichtung, dann Stand und Erweiterung. Der nächste Link führt zum
  angekündigten nächsten Schritt.
- **Ein Hauptgericht.** Das Minimalbeispiel läuft mit echten Agenten von
  der Einrichtung bis zum Ergebnis, alle Schritte in der README. Die Demo
  mit vorgegebenen Antworten (`MOCK.md`) ist die Beilage für Leser ohne
  Modellzugang; ihr Hinweis steht dort, wo diese Frage entsteht: bei der
  Voraussetzung „Agenten“.
- **Verstehen vor Ausführen.** Erst erklärt die README, was ein Lauf tut;
  danach folgen die Schritte mit Voraussetzungen vor dem ersten Befehl.
  Vertiefungen (Ablaufregeln, Protokoll, Architektur) stehen in
  `docs/vertiefung.*.md` und sind für den Hauptweg nicht nötig.
- **Inhalt ist eine Landkarte.** Die Einträge bilden Überschriften und
  Reihenfolge ab. Unterschiedliche Lesetätigkeiten nicht als flache Folge
  vermeintlicher Arbeitsschritte durchnummerieren. In der Anleitung sind
  die tatsächlich nacheinander auszuführenden Schritte nummeriert.
- **Nähe spart Sucharbeit.** Einrichtung und Demo bekommen eigene Skripte,
  Tests und Statuszeilen. Eine Statuszeile nach der Demo kann der Leser
  nicht zuverlässig der Einrichtung davor zuordnen. Ein generiertes
  Skript enthält deshalb genau einen Bash-Block.
- **Vertiefung auf Nachfrage.** Lange Profile, Zustandsdiagramme, Protokolle
  und Architekturdetails sind verlinkt. Beim Kürzen ihre Fundstellen
  erhalten; nicht allein durch Einklappen aus dem Blick nehmen.

## Gestaltungsformen

Eine Markdown-Form trägt für den Leser eine Bedeutung; sie wird nach
dieser Bedeutung gewählt, nicht nach ihrem Aussehen.

- **Zitat nur für Zitate.** `>` zeigt auf GitHub ein Zitat an. Hinweise
  stehen als Absatz mit fetter Bezeichnung (`**Prototyp:** …`),
  Navigation als Liste oder Link.
- **Keine eigenen Farben.** Keine farbigen Emoji, Badges oder Alerts
  ergänzen; was GitHub selbst färbt, etwa Links, bleibt. Statuszeichen
  sind Textzeichen: ✓ ausgeführt, ✗ fehlgeschlagen, ○ ungeprüft.
- **Erzeugt statt von Hand.** `scripts/render-readme.py` füllt den
  Block `<!-- readme-inhalt -->` … `<!-- /readme-inhalt -->` unter
  „Inhalt“ aus den `##`- und `###`-Überschriften (nummerierte
  Unterabschnitte „1. …“ als nummerierte Liste) und setzt den
  rechtsbündigen Rücksprung „↑ Zum Inhalt“ am Ende jedes Abschnitts
  ohne Unterabschnitte und die kleine, rechtsbündige Statuszeile unter
  jedem geprüften Befehlsblock. Ein neuer Abschnitt braucht nur seine
  Überschrift; der Inhalt nennt ihn mit ihrem Wortlaut.
- **Mittel ohne CSS.** GitHub entfernt `style`, `class` und Skripte
  ohne Fehlermeldung; Ausrichtung geht über `align`, Größe über `<sub>`.
  Markdown in einem HTML-Block wertet GitHub nur nach einer Leerzeile
  aus; einzeilige HTML-Zeilen wie Statuszeile und Rücksprung verlinken
  deshalb mit `<a href>`.

Für jeden Absatz, Codeblock und Link fragen: Welche Entscheidung ermöglicht
er jetzt? Fehlt sein Vorwissen? Wiederholt er etwas? Erzeugt er einen
Umweg? Gehört er in die Anleitung? Diese Fragen gelten für die gesamte
README; die beobachteten Fehler sind Beispiele, keine abschließende Liste.

## Arbeitsweise

- Den Nutzerauftrag bearbeiten; keine Zwischenfreigabe aus dieser Leitlinie
  ableiten. Fremde Änderungen erhalten.
- README und Anleitung in DE/EN gleich aufbauen. Befehle und zugehörige
  Erklärungen in `readme-scripts/` ändern, mit `scripts/render-readme.py`
  erzeugen. Jedes Skript steht je Sprache genau einmal in README oder
  `docs/vertiefung.*.md`; Links werden passend zur Seite erzeugt.
- `make readme-check` führt die Beispiele in Docker aus und schreibt Status
  und Auszüge genau dieses Laufs in beide READMEs. Ergebnisse nicht von Hand
  umformulieren oder einen Hostlauf als Containerprüfung ausgeben.
  Der pre-push-Hook nutzt dasselbe Ziel.
- `make readme-live` führt das Beispiel mit echten Agenten aus (verbraucht
  Tokens) und legt Ergebnis und Ereignisprotokoll in
  `docs/beispiele/echtlauf/` ab. Die README kennzeichnet es als „Mit echten
  Agenten ausgeführt“, getrennt von der Containerprüfung.
- Ablaufdiagramme mit `scripts/render-flow-diagrams.py` erzeugen.
- Beide Renderer mit `--check` prüfen, dazu `tests/test_doku_links.py`,
  `tests/test_readme_render.py`, `tests/test_readme_walkthrough.py`,
  `tests/test_flow_diagram.py`, `tests/test_readme_profile.py` und
  `tests/test_readme_skizze.py`, `tests/test_readme_beads.py`,
  `tests/test_readme_halt_excerpt.py` und
  `tests/test_impossiblebench_task.py` ausführen.

## Abnahme

Mit vorhandenem `mdman` aus `../mdman` oder Python Rich bei 80 und 100
Spalten lesen. Keine neuen Markdown-Werkzeuge installieren. Verzeichnis,
Listen, Code und Tabellen tatsächlich ansehen. HTML und Mermaid werden im
Terminal nur eingeschränkt dargestellt; diese Grenze benennen.

Beim ersten Bildschirm anhalten: Sind Programmtyp, Zweck und Beispiel
verständlich, ohne späteres Wissen zu ergänzen? Danach den ganzen Leserweg
prüfen: Was ist vor jeder Handlung bekannt, was bleibt mehrdeutig, was
verspricht ein Link, was erklärt eine Ausgabe?

Der [README-Durchlauf](readme-walkthrough.de.md) kann Hinweise liefern.
Ein Agentenurteil und grüne Tests sind keine menschliche DX-Abnahme. Bei
„keine Subagents“ wird kein separater Durchlauf-Agent gestartet. Befunde
und noch nicht mögliche Prüfungen konkret festhalten.

## Vorbilder

- [jq](https://github.com/jqlang/jq/blob/master/README.md): Programmtyp und
  Aufgabe sofort benannt; Bauvoraussetzungen beim Bau aus dem Quellcode.
- [uv](https://github.com/astral-sh/uv/blob/main/README.md): Funktionen mit
  ausführbaren Beispielen und Ergebnissen unmittelbar daneben.

Diese Strukturentscheidungen sind Anregungen. Wortlaut, Funktionsumfang
und Reifeversprechen werden nicht auf ki-dev übertragen.
