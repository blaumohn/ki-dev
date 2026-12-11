"""Quellenverweise: Filter gegen die echte Konfiguration, Bestand."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from jsonschema import ValidationError

from ki_dev import source_citations as sc

ROOT = Path(__file__).resolve().parent.parent
RULES = sc.load_config(ROOT).rules
SESSION = "81cbe3e6"


def quelle(short: str, ref: str | None = None, **extra) -> dict:
    return {
        "id": f"ki-dev-ablauf-{short}",
        "issue_type": "quelle",
        "status": "pinned",
        "external_ref": ref,
        **extra,
    }


def names(
    text: str, sources: dict[str, str] | None = None
) -> list[str]:
    found = sc.scan_text(text, "f", RULES, sources or {})
    return [finding.rule for finding in found]


@pytest.mark.parametrize(
    ("text", "rule"),
    [
        (f"Claude-Sitzung {SESSION}", "sitzung-im-text"),
        (f"Codex-Sitzung `{SESSION}`", "sitzung-im-text"),
        (f"claude:{SESSION}#L1-L2", "sitzung-in-metadaten"),
        (
            f".local/var/transcripts/261108T15_claude_{SESSION}.jsonl",
            "transkript-pfad",
        ),
        (
            f"~/.local/share/ki-dev/transcripts/x_{SESSION}.jsonl",
            "transkript-pfad",
        ),
        (f"261108T15_claude_{SESSION} P3-4", "transkript-dateiname"),
        (f".local/handoff/claude/{SESSION}-x", "handoff-ordner"),
        ("Sitzung …b1d0d", "sitzungs-suffix"),
        ("bd:ki-dev-ablauf-jz8n", "volle-id-im-verweis"),
        ("Quellen-Bead ki-dev-ablauf-jz8n", "volle-id-im-verweis"),
    ],
)
def test_outdated_form_is_found(text, rule):
    assert rule in names(text)


@pytest.mark.parametrize(
    "text",
    [
        "Quellen-Bead jz8n",
        "bd:jz8n#L2-L13",
        "bd:anderes-projekt-abc",
        "Eine Claude-Sitzung ohne Kennung",
        "```\nki-dev session export 261005T22_x_0de11ef0.jsonl\n```",
    ],
)
def test_current_form_and_code_block_pass(text):
    assert names(text) == []


def test_finding_names_exact_replacement():
    [finding] = sc.scan_text(
        f"Claude-Sitzung {SESSION}", "f", RULES, {SESSION: "jz8n"}
    )
    assert finding.use == "Quellen-Bead jz8n"
    assert finding.place == "f:1"


def test_closed_and_source_beads_are_not_linted():
    old = f"Claude-Sitzung {SESSION}"
    rows = [
        {"id": "p-a", "status": "closed", "notes": old},
        quelle("b", SESSION, notes=old),
        {"id": "p-c", "status": "open", "notes": old},
    ]
    found = list(sc.scan_beads(rows, RULES))
    assert [item.place for item in found] == ["Bead p-c notes:1"]


def test_metadata_keys_and_values_are_linted():
    rows = [
        {
            "id": "p-a",
            "status": "open",
            "metadata": {f"claude:{SESSION}": [f"codex:{SESSION}"]},
        }
    ]
    assert len(list(sc.scan_beads(rows, RULES))) == 2


def test_cited_ids_reads_lists_and_metadata_form():
    text = (
        "Quellen-Beads a1, `b2` und c3; "
        "bd:d4#L1 und bd:ki-dev-ablauf-e5"
    )
    assert sc.cited_ids(text) == {"a1", "b2", "c3", "d4", "e5"}


def test_transcripts_follow_the_default_location(data_home):
    config = sc.load_config(ROOT)
    assert config.transcripts == data_home / "ki-dev/transcripts"


def test_transcripts_key_is_rejected(tmp_path):
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    header = "[tool.ki-dev.source_citations]\n"
    assert header in text
    (tmp_path / "pyproject.toml").write_text(
        text.replace(header, header + 'transcripts = "t"\n'),
        encoding="utf-8",
    )
    with pytest.raises(ValidationError, match="transcripts") as error:
        sc.load_config(tmp_path)
    assert error.value.validator == "additionalProperties"


def config(tmp_path: Path) -> sc.Config:
    transcripts = tmp_path / "t"
    documents = tmp_path / "d"
    transcripts.mkdir()
    documents.mkdir()
    return sc.Config((), (), transcripts, documents, RULES)


def transcript(cfg: sc.Config, session: str, digest: str) -> None:
    head = json.dumps({"source_digest": digest})
    path = cfg.transcripts / f"261108T15_claude_{session}.jsonl"
    path.write_text(head + "\n", encoding="utf-8")


def test_inventory_states(tmp_path):
    cfg = config(tmp_path)
    transcript(cfg, "aaaaaaaa", "stand1")
    transcript(cfg, "bbbbbbbb", "neu")
    (cfg.documents / "ki-dev-ablauf-doc1_notiz.md").write_text("x")
    key = {"handoff": {"source_key": "claude:u:alt:p"}}
    rows = [
        quelle("ok1", "aaaaaaaa"),
        quelle("ch1", "bbbbbbbb", metadata=key),
        quelle("no1", "cccccccc"),
        quelle("doc1"),
        quelle("nod1"),
        quelle("unzitiert", "dddddddd"),
        {"id": "ki-dev-ablauf-arb1", "issue_type": "task"},
    ]
    text = "Quellen-Beads ok1, ch1, no1, doc1 und nod1; bd:arb1"
    result = sc.inventory(rows, [text], cfg)
    assert result.present == ["doc1", "ok1"]
    assert result.changed == ["ch1"]
    assert result.missing == ["no1", "nod1"]
    assert result.cited == 5
    assert result.invalid == []


DIGEST = "a" * 64


@pytest.mark.parametrize(
    ("key", "state"),
    [
        (None, "present"),
        (f"claude:aaaaaaaa:{DIGEST}:p", "present"),
        (f"claude:aaaaaaaa:{'b' * 64}:p", "changed"),
        (f"claude:aaaaaaaa:{DIGEST}", "changed"),
        ("", "changed"),
    ],
)
def test_inventory_judges_the_source_key(tmp_path, key, state):
    cfg = config(tmp_path)
    transcript(cfg, "aaaaaaaa", DIGEST)
    metadata = None if key is None else {"handoff": {"source_key": key}}
    row = quelle("q1", "aaaaaaaa", metadata=metadata)
    result = sc.inventory([row], ["Quellen-Bead q1"], cfg)
    assert getattr(result, state) == ["q1"]


@pytest.mark.parametrize(
    "text",
    [
        "Quellen-Bead mit Typ quelle",
        "Quellen-Bead vk4o, 2026-10-07",
        "Quellen-Beads vk4o, 5 Nachrichten",
        "Stand laut Quellen-Bead 701ca0e9…0860dfb",
    ],
)
def test_inventory_ignores_words_and_numbers(tmp_path, text):
    rows = [quelle("vk4o", "aaaaaaaa")]
    result = sc.inventory(rows, [text], config(tmp_path))
    assert result.invalid == []


def test_inventory_reports_invalid_citations(tmp_path):
    rows = [{"id": "ki-dev-ablauf-arb1", "issue_type": "task"}]
    text = "Quellen-Bead arb1, Quellen-Bead 0d4"
    result = sc.inventory(rows, [text], config(tmp_path))
    assert sorted(result.invalid) == ["0d4", "arb1"]


def test_inventory_without_local_store_is_unverifiable(tmp_path):
    cfg = sc.Config(
        (), (), tmp_path / "fehlt", tmp_path / "fehlt", RULES
    )
    rows = [quelle("ok1", "aaaaaaaa")]
    result = sc.inventory(rows, ["Quellen-Bead ok1"], cfg)
    assert result.unverifiable == ["ok1"]
    assert result.missing == []


@pytest.fixture(name="project")
def fixture_project(tmp_path, monkeypatch):
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    target = tmp_path / "pyproject.toml"
    target.write_text(pyproject, encoding="utf-8")
    doc = tmp_path / "doc.md"
    monkeypatch.setattr(sc, "tracked_files", lambda *_: [doc])
    monkeypatch.setattr(
        sc, "load_beads", lambda _: [quelle("jz8n", SESSION)]
    )
    return tmp_path, doc


def test_main_fails_on_outdated_and_reports_both(project, capsys):
    root, doc = project
    doc.write_text(f"Claude-Sitzung {SESSION}\n", encoding="utf-8")
    assert sc.main([], root) == 1
    out = capsys.readouterr().out
    assert "→ Quellen-Bead jz8n" in out
    assert "Veraltete Verweise: 1." in out
    assert "Bestand:" in out


def test_main_passes_and_serializes(project, capsys):
    root, doc = project
    doc.write_text("Quellen-Bead jz8n\n", encoding="utf-8")
    assert sc.main(["--json"], root) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["findings"] == []
    assert report["beads_read"] is True
    assert report["inventory"]["unverifiable"] == ["jz8n"]


def test_main_without_beads_checks_files_and_says_so(
    project, monkeypatch, capsys
):
    root, doc = project
    monkeypatch.setattr(sc, "load_beads", lambda _: None)
    doc.write_text("Quellen-Bead jz8n\n", encoding="utf-8")
    assert sc.main([], root) == 0
    assert "Beads nicht lesbar" in capsys.readouterr().out


def test_session_reference(project, capsys):
    root, _ = project
    assert sc.main(["--sitzung", f"{SESSION}-813e"], root) == 0
    assert capsys.readouterr().out == "Quellen-Bead jz8n\nbd:jz8n\n"
    assert sc.main(["--sitzung", "00000000"], root) == 1
