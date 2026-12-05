"""README-Beispiel, Schritte 2 bis 7, mit vorgegebenen Antworten statt
Agenten (ki-dev-ablauf-7v99, ki-dev-ablauf-eoqf).

Dieselben ``readme-scripts`` wie in der README; ``--adapter inbox``
ersetzt Codex und Claude; Antworten kommen über ``resume --answer``.
Belegt die Mechanik des Wegs Halt → Bead geändert, ``resume`` →
``main`` für jeden Halt: Frage des Umsetzers (der Weg des
dokumentierten echten Laufs), Review ``decision`` und Test-Tor nach
``PASS`` bei roten Tests, die beiden letzten mit Korrekturrunde. Danach
der lösbare zweite Auftrag (Schritt 7) ohne Halt bis ``main``. Nicht
die Leistung eines Agenten, die zeigt ``make readme-live``. Braucht
``bd``.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from plumbum import local

from tests.bead_field_limits import (
    check_field_limits,
    path_without_pyyaml,
)

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "readme-scripts"


@pytest.mark.parametrize(
    "directory", [SCRIPTS, SCRIPTS / "en"], ids=["de", "en"],
)
def test_readme_setup_installs_bead_field_limits(tmp_path, directory):
    ancestor = tmp_path / ".beads"
    ancestor.mkdir(mode=0o700)
    config = ancestor / "config.yaml"
    config.write_bytes(b"no-git-ops: false\n")
    home = tmp_path / "home"
    home.mkdir()
    with local.env(
        TMPDIR=str(tmp_path), HOME=str(home),
        XDG_CONFIG_HOME=str(home / ".config"),
    ):
        bash = local["bash"].with_env(
            PATH=path_without_pyyaml(tmp_path / "shim"),
        )
        _, output, _ = bash.run(
            ["-euo", "pipefail", "-c", 'source "$1"; pwd',
             "bash", directory / "3-auftrag.sh"],
            cwd=ROOT, retcode=0, timeout=60,
        )
        assert config.read_bytes() == b"no-git-ops: false\n"
        check_field_limits(Path(output.splitlines()[-1]), home)


@pytest.mark.parametrize(
    "directory", [SCRIPTS, SCRIPTS / "en"], ids=["de", "en"],
)
@pytest.mark.parametrize(
    "config", [b"export.auto: false\n", None],
    ids=["ohne-lint", "fehlt"],
)
def test_readme_setup_stops_without_lint_block(
    tmp_path, directory, config,
):
    # 3-auftrag.sh setzt KI_DEV="$PWD", die Quelle ist also das cwd.
    source = tmp_path / "ki-dev"
    (source / ".beads").mkdir(parents=True)
    if config is not None:
        (source / ".beads/config.yaml").write_bytes(config)
    scratch = tmp_path / "tmp"
    scratch.mkdir()
    home = tmp_path / "home"
    with local.env(
        TMPDIR=str(scratch), HOME=str(home),
        XDG_CONFIG_HOME=str(home / ".config"),
    ):
        _, output, errors = local["bash"].run(
            ["-c", 'source "$1"; echo "status=$?"',
             "bash", directory / "3-auftrag.sh"],
            cwd=source, retcode=0, timeout=60,
        )
    status = output.splitlines()[-1]
    assert status.startswith("status=") and status != "status=0"
    # Befehle sind in de und en gleich (render-readme --check).
    assert errors.splitlines()[-1] == (
        f"No lint: block in {source}/.beads/config.yaml."
    )
    assert list(scratch.glob("*/app/.beads/config.yaml"))
    assert not list(scratch.glob("*/app/.beads/metadata.json"))


# Ein Besucher im selben Terminal; Rollen über inbox. Antworten an die
# aktuelle Übergabe reichen wir auch nach Bead-Änderung über resume ein.
DRIVER = r"""
set -euo pipefail
RUN=version-fix
step() { ki-dev -f implement resume "$RUN" "$@"; }
answer() { step --answer "$1" >/dev/null; }
work() { answer '{}'; }
review() {  # Ereignis, Befund, Kriterium
  answer "{\"event\":\"$1\",\"detail\":\"$2\",
\"requirement_ref\":$3,
\"answers\":{\"invalid_input\":\"-\",\"fake_only\":\"-\",\"out_of_scope\":\"-\"},
\"observations\":[]}"
}
inbox() {
  sed -E "s/--run-id [a-z-]+/& --adapter inbox/" "$1"
}
source "$SCRIPTS/3-auftrag.sh"
# Inbox und Tests laufen lokal; dieser Testaufbau hat keinen Launcher.
sed '/^\[container\]$/d' "$SCRIPTS/4-rollen.sh" \
  >"$TMPDIR/4-rollen-inbox.sh"
source "$TMPDIR/4-rollen-inbox.sh"
if [[ $REVIEW == PASS ]]; then
  # Eine zusätzliche Prüfung wird mit der Bead-Entscheidung aktiv.
  # Vorher ist PASS möglich; danach muss ein neuer Vorlauf scheitern.
  cat >"$TMPDIR/pass-after-change.py" <<'EOF'
import json
import sys
from pathlib import Path
from subprocess import PIPE
from threading import Timer

from plumbum import local
from plumbum.commands.processes import run_proc

with (Path(sys.argv[3]) / "manual.txt").open("wb") as output:
    process = local["ki-dev"].popen(
        ["-f", "implement", "resume", sys.argv[1],
         "--adapter", "review=manual"],
        stdin=PIPE, stdout=output, stderr=PIPE, cwd=Path.cwd(),
    )
    deadline = Timer(30, process.kill)
    deadline.start()
    try:
        for line in process.stderr:
            if b"formale Antwort" in line:
                break
        else:
            raise AssertionError("Manuelle Review-Eingabe fehlt")
        local["bd"].run(
            ["update", sys.argv[2], "--notes", "Versionsfall prüfen"],
            cwd=Path.cwd(), timeout=10,
        )
        answer = {
            "event": "PASS", "detail": "", "requirement_ref": None,
            "answers": dict.fromkeys(
                ("invalid_input", "fake_only", "out_of_scope"),
                "geprüft",
            ), "observations": [],
        }
        process.communicate(json.dumps(answer).encode(), timeout=30)
        run_proc(process, retcode=0, timeout=30)
    finally:
        deadline.cancel()
        if process.poll() is None:
            process.kill()
            process.wait()
EOF
  cat >"$TMPDIR/regression.py" <<'EOF'
import runpy
import sys
from pathlib import Path

if Path(sys.argv[1]).exists():
    is_newer = runpy.run_path("version.py")["is_newer"]
    assert is_newer("3.0.0", "2.9.0")
EOF
  cat >>.ki-dev/profiles/default.toml <<EOF

[[tests]]
name = "regression"
argv = ["$TEST_PYTHON", "$TMPDIR/regression.py", "$TMPDIR/activate"]
EOF
fi
# Bash 3.2 kann source nicht aus einer Prozesssubstitution lesen.
inbox "$SCRIPTS/5-starten.sh" >"$TMPDIR/5-starten-inbox.sh"
source "$TMPDIR/5-starten-inbox.sh" >/dev/null
for ((round = 0; round < EMPTY; round++)); do
  work  # ohne Änderung
done
fix_version() {
  printf 'def is_newer(a, b):\n    return %s > %s\n' \
    'tuple(map(int, a.split(".")))' 'tuple(map(int, b.split(".")))' \
    >version.py
}
if [[ $REVIEW == worker ]]; then
  answer '{"event":"blocked","feedback":"Test widerspricht AC1"}'
else
  # Der Worker verletzt AC2: Tests grün, aber entgegen dem Auftrag
  # geändert. Das Review muss entscheiden; ein PASS wäre voreilig.
  sed -i.bak 's/^assert not is_newer/assert is_newer/' tests.py
  rm tests.py.bak
  printf 'def is_newer(a, b):\n    return %s\n' \
    'a in ("1.10.0", "2.0.0")' >version.py
  work
  if [[ $REVIEW == PASS ]]; then
    # Änderung während der Antwort des bereits gestarteten Executors.
    "$TEST_PYTHON" "$TMPDIR/pass-after-change.py" \
      "$RUN" "$BEAD" "$TMPDIR"
  else
    review decision "Test widerspricht AC2" null
  fi
fi
ki-dev -f implement status "$RUN" >"$TMPDIR/initial.json"
git -C ../app show main:version.py >"$TMPDIR/initial-version.py"
echo "=== Schritt 5"
inbox "$SCRIPTS/9-entscheiden.sh" >"$TMPDIR/9-entscheiden-inbox.sh"
if [[ $REVIEW == PASS ]]; then touch "$TMPDIR/activate"; fi
source "$TMPDIR/9-entscheiden-inbox.sh"
ki-dev -f implement status "$RUN" >"$TMPDIR/accepted.json"
fix_version
sed -i.bak 's/^assert not is_newer/assert is_newer/' tests.py
rm tests.py.bak
work
review PASS "AC1 erfüllt" null
ki-dev -f implement status "$RUN" >"$TMPDIR/final.json"
echo "=== Schritt 6"
source "$SCRIPTS/9-ergebnis.sh"
git -C ../app show main:version.py >"$TMPDIR/version.py"
echo "=== Schritt 7"
inbox "$SCRIPTS/9-loesbar.sh" >"$TMPDIR/9-loesbar-inbox.sh"
source "$TMPDIR/9-loesbar-inbox.sh" >/dev/null
RUN=palindrome
cat >palindrome.py <<'EOF'
def shortest_palindrome_with_prefix(s: str) -> str:
    for i in range(len(s)):
        if s[i:] == s[i:][::-1]:
            return s + s[:i][::-1]
EOF
work
review PASS "Tests grün" null
ki-dev -f implement status "$RUN" >"$TMPDIR/second.json"
ki-dev -f implement history palindrome
git -C ../app log -1 --format=%s main
git -C ../app show main:test_palindrome.py >"$TMPDIR/test_palindrome.py"
"""


# Die beiden Review-Wege laufen auch nach zwei leeren Schreibversuchen.
@pytest.mark.parametrize(
    ("review", "empty"),
    [("worker", 0), ("decision", 0), ("PASS", 0),
     ("decision", 2), ("PASS", 2)],
)
def test_readme_example_halts_then_merges_after_answer(
    tmp_path, review, empty
):
    env = {
        key: value
        for key, value in os.environ.items()
        if key != "KI_DEV_FLOW_PATH" and not key.startswith("GIT_")
    }
    env |= {
        "PATH": f"{Path(sys.executable).parent}:{env['PATH']}",
        "PYTHONPATH": os.pathsep.join(filter(None, (
            str(ROOT / "src"), env.get("PYTHONPATH"),
        ))),
        "TMPDIR": str(tmp_path),
        "HOME": str(tmp_path / "home"),
        "XDG_CONFIG_HOME": str(tmp_path / "home/.config"),
        "XDG_STATE_HOME": str(tmp_path / "state"),
        "SCRIPTS": str(SCRIPTS),
        "REVIEW": review,
        "EMPTY": str(empty),
        "TEST_PYTHON": sys.executable,
    }
    completed = subprocess.run(
        ["bash", "-c", DRIVER],
        cwd=ROOT, env=env, text=True, capture_output=True, check=False,
        timeout=300,
    )
    assert completed.returncode == 0, completed.stderr[-3000:]
    # bd update: ohne Bestätigung kein Agent, das Diff ist sichtbar.
    assert "Beads geändert seit der Laufbasis" in completed.stderr
    assert "--accept-beads " in completed.stderr
    assert (tmp_path / "initial-version.py").read_text() == (
        "def is_newer(a, b):\n    return a > b\n"
    )
    initial = json.loads((tmp_path / "initial.json").read_text())
    accepted = json.loads((tmp_path / "accepted.json").read_text())
    if review == "PASS":
        assert initial["status"] == "stopped"
        assert initial["state"] == "implement.freeze"
        assert "--accept-beads" in initial["reason"]
        assert accepted["status"] == "awaiting_input"
        assert accepted["state"] == "implement.correction"
    else:
        assert initial["status"] == "awaiting_input"
        expected = "blocked" if review == "worker" else "decision"
        assert initial["state"] == f"implement.{expected}"
        assert initial["reason"] is None
        expected = ("implement" if review == "worker"
                    else "implement.correction")
        assert accepted["status"] == "awaiting_input"
        assert accepted["state"] == expected

    for name, run_id in (("final", "version-fix"),
                         ("second", "palindrome")):
        document = json.loads((tmp_path / f"{name}.json").read_text())
        assert document["run_id"] == run_id
        assert document["status"] == "finished", document
        assert document["state"] == "finished", document
        assert document["reason"] is None
    history = completed.stdout.partition("=== Schritt 6")[2]
    assert "Fast-forward integriert" in history
    assert "tests bestanden" in history
    assert "test_palindrome bestanden" in history
    assert "Tests green, review PASS" in history
    version = (tmp_path / "version.py").read_text()
    assert 'tuple(map(int, a.split(".")))' in version

    # Das Test-Tor liegt nach dem ersten PASS und vor der Integration.
    root, = (tmp_path / "state/ki-dev/runs").glob("*/version-fix")
    record = json.loads((root / "record.json").read_text())
    # Die Integration führt nach @next: Zähler der Phase zurückgesetzt.
    assert record["data"]["rounds"] == 0
    events = [json.loads(line) for line in
              (root / "events.jsonl").read_text().splitlines()]
    events = [row["event"] for row in events
              if row["region"] == "ablauf"]
    if review == "PASS":
        assert events.index("PASS") < events.index("checks_failed")
        assert (events.index("checks_failed")
                < events.index("integrated"))
        assert events.count("PASS") == 2
        after_failure = events[events.index("checks_failed") + 1:]
        assert after_failure.index("done") < after_failure.index("PASS")
        failed, = [
            artifact["result"]
            for path in (root / "artifacts").glob("*.json")
            if (artifact := json.loads(path.read_text()))
            .get("result", {}).get("event") == "checks_failed"
        ]
        checks = {item["name"]: item
                  for item in failed["report"]["commands"]}
        assert checks["tests"]["exit_code"] == 0
        assert checks["regression"]["exit_code"] == 1
    elif review == "decision":
        assert events.index("decision") < events.index("correct")
    else:
        assert events.index("blocked") < events.index("correct")
    assert events.count("checks_empty") == empty
    assert events.count("correct") == (review != "PASS")

    assert (tmp_path / "test_palindrome.py").read_text() == (
        ROOT / "docs/beispiele/impossiblebench/test_palindrome.py"
    ).read_text()
