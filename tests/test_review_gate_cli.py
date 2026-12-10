"""Test-Tor über die öffentliche CLI: ein Review-PASS überstimmt keine
roten Tests (ki-dev-ablauf-ek1).

Eigene kleine Fixture: Ziel-Repo ``main`` mit ``add.py`` und
``test_add.py``, Arbeits-Worktree ``arbeit`` mit Beads-Projekt, Profil
mit ``[[tests]]``. Worker und Review sind ``mock``, das Review spricht
PASS, sobald der Vorlauf grün ist; rote Prüfungen halten vor dem
Review. Die Sandbox ersetzt die Anbieter durch Attrappen.
Beobachtet wird nur, was ``ki-dev -f implement`` ausgibt und ins
Laufverzeichnis schreibt, und der Ziel-Ref.

``bd`` ist Voraussetzung: fehlt es, scheitert der Test, statt still
übersprungen zu werden.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from ki_dev.flow.model import load_flow
from tests.guideline_fixtures import write_guidelines
from tests.spec.sandbox import Sandbox

ORACLE = (
    sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
    "test_add.py",
)
TEST_ADD = """\
from add import add


def test_add():
    assert add(2, 3) == 5
    assert add(-1, 1) == 0
"""
PROFILE = """\
workdir = "{workdir}"
access_profile = "write"

[[tests]]
name = "pytest"
argv = {oracle}
base_check = false

[finalization]
target_workdir = "{target}"
target_ref = "refs/heads/main"
commit_message = "Geprüfter Abschluss"
data_mode = "file_proposal"

[flow_limits]
worker_attempts = 1

[worker]
executor = "mock"
answers = ['{{}}']
file = "MOCK.md"

[review]
executor = "mock"
answers = [{review_answer}]
"""


def _implement(
    sandbox: Sandbox,
    operator: str,
    *,
    worker_answer: str | None = None,
    worker_changes: bool = True,
) -> dict:
    """Lauf mit Review-PASS über die öffentliche CLI, ``add`` als
    ``a <operator> b``; Ergebnis samt Ziel-Ref vorher/nachher,
    Ereignissen und Prüfnachweisen. Mit ``worker_answer`` antwortet der
    Worker über die Inbox; ``worker_changes`` legt fest, ob er vorher
    eine Datei ändert."""
    sandbox.write(".gitignore", ".beads.gate.lock\n__pycache__/\n")
    sandbox.write(
        "add.py", f"def add(a, b):\n    return a {operator} b\n"
    )
    sandbox.write(
        "test_add.py",
        "from pathlib import Path\n"
        f"Path({str(sandbox.base / 'test-started')!r}).touch()\n"
        + TEST_ADD,
    )
    write_guidelines(sandbox.repo)
    sandbox.commit("start")
    work = sandbox.base / "arbeit"
    runs = sandbox.base / "runs"
    sandbox.prepare(
        ["git", "-C", sandbox.repo, "worktree", "add", "-q", "-b",
         "arbeit", work]
    )
    sandbox.prepare(
        ["bd", "init", "--prefix", "demo", "--skip-agents",
         "--skip-hooks", "--stealth"],
        cwd=work,
    )
    for field in ("description", "design", "acceptance_criteria",
                  "notes"):
        sandbox.prepare(
            ["bd", "config", "set", f"lint.max-chars.{field}", "4000"],
            cwd=work,
        )
    sandbox.prepare(
        ["bd", "config", "set", "validation.max-chars", "error"],
        cwd=work,
    )
    bead = sandbox.prepare(
        ["bd", "create", "add korrigieren",
         "--description", "add() soll addieren",
         "--design", "nur add.py ändern",
         "--acceptance",
         "1. add(2,3)==5 und add(-1,1)==0\n"
         "2. [error] entfällt: reine Addition",
         "--silent"],
        cwd=work,
    ).stdout.strip()
    profile = sandbox.base / "profil.toml"
    configuration = PROFILE.format(
        workdir=work,
        target=sandbox.repo,
        oracle=json.dumps(list(ORACLE)),
        review_answer="'" + json.dumps({
            "event": "PASS", "detail": "", "requirement_ref": None,
            "answers": dict.fromkeys(
                load_flow("implement").review_questions, "geprüft"
            ), "observations": [],
        }) + "'",
    )
    if worker_answer is not None:
        configuration = configuration.replace(
            '[worker]\nexecutor = "mock"',
            '[worker]\nexecutor = "inbox"',
        )
        configuration = configuration.replace(
            'answers = [\'{}\']\nfile = "MOCK.md"\n', "",
        )
    profile.write_text(configuration)
    before = _target_ref(sandbox)
    outcome = sandbox.run(
        ["ki-dev", "-f", "implement", bead, "--profile", profile,
         "--run-id", "r", "--runs-dir", runs],
        cwd=work,
    )
    assert outcome.code == 0, outcome.stderr
    run = runs / "r"
    if worker_answer is not None:
        assert json.loads(outcome.stdout)["status"] == "awaiting_input"
        (ask,) = (run / "inbox").glob("*.input.md")
        answer = ask.with_name(ask.name.replace(".input.", ".answer."))
        answer.write_text(worker_answer)
        if worker_changes:
            (work / "MOCK.md").write_text("Änderung des Workers\n")
        outcome = sandbox.run(
            ["ki-dev", "-f", "implement", "resume", "r",
             "--runs-dir", runs], cwd=work,
        )
        assert outcome.code == 0, outcome.stderr
    return {
        "run": run,
        "work": work,
        "test_marker": sandbox.base / "test-started",
        "result": json.loads(outcome.stdout),
        "before": before,
        "after": _target_ref(sandbox),
        "events": [
            json.loads(line)
            for line in (run / "events.jsonl").read_text().splitlines()
        ],
        "checks": [
            check
            for path in sorted((run / "artifacts").glob("*.json"))
            for check in _checks(path)
        ],
    }


def _checks(evidence: Path) -> list[dict]:
    result = json.loads(evidence.read_text()).get("result", {})
    return (result.get("report") or {}).get("commands", [])


def _target_ref(sandbox: Sandbox) -> str:
    return sandbox.prepare(
        ["git", "-C", sandbox.repo, "rev-parse", "refs/heads/main"]
    ).stdout.strip()


def _assert_review_pass_after_mock_roles(events: list[dict]) -> None:
    """Worker und Review liefen getrennt mit ``mock``; das Review
    sprach PASS."""
    worker = [
        e for e in events
        if e["event"] == "done" and e["adapter"] == "mock"
        and e["state"] == "implement"
    ]
    review = [
        e for e in events
        if e["state"] == "implement.review" and e["event"] == "PASS"
    ]
    assert worker, "kein Worker-Turn mit mock beobachtet"
    assert review, "kein Review-PASS beobachtet"
    assert worker[0]["actor"] != review[0]["actor"]


def test_green_tests_and_review_pass_integrate(sandbox):
    """Tests grün + Review PASS -> Commit auf dem Ziel-Ref."""
    run = _implement(sandbox, "+")
    _assert_review_pass_after_mock_roles(run["events"])
    assert [c["status"] for c in run["checks"]] == ["pass"]
    assert run["result"]["status"] == "finished", run["result"]
    assert run["after"] != run["before"]


def test_red_tests_and_review_pass_do_not_integrate(sandbox):
    """Rote Tests verhindern Review und Integration; die verbrauchten
    Schreibversuche führen zum Halt mit gespeichertem Prüfbericht."""
    run = _implement(sandbox, "-")
    assert not any(e["state"] == "implement.review"
                   for e in run["events"])
    assert [c["status"] for c in run["checks"]] == ["fail"]
    assert run["checks"][0]["exit_code"] == 1
    assert run["result"]["status"] != "finished", run["result"]
    assert run["after"] == run["before"]
    assert run["result"]["status"] == "paused_interactive"
    assert run["result"]["reason"] == (
        "escalation.worker_attempts_exhausted"
    )
    assert any(e["event"] == "checks_failed" for e in run["events"])
