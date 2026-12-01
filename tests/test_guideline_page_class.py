"""Seitenklasse statt Kramdown im Regeltext: Vertrag und Renderer."""

import copy
from pathlib import Path

import pytest

from ki_dev.ops.context.guidelines import (
    GuidelineContractError,
    parse_guideline_document,
    render_guideline_block,
    render_guideline_documents,
    select_guidelines,
)
from ki_dev.ops.context.guidelines_source import (
    load_guidelines,
    sync_guideline_documents,
)
from tests.guideline_fixtures import SOURCES, guideline_data

REPO = Path(__file__).resolve().parents[1]
SOURCE = SOURCES[0]


def _data(**section):
    data = copy.deepcopy(guideline_data("Q0"))
    data["sections"][0].update(section)
    return data


def _problems(data):
    with pytest.raises(GuidelineContractError) as caught:
        parse_guideline_document(SOURCE, data)
    return caught.value.problems


def test_kramdown_line_in_text_is_rejected_with_field_path():
    text = "## Titel\n{: .geheim-klasse }\n\n- Regel"
    assert _problems(_data(text=text)) == (
        "sections[0].text: Kramdown-Attribut im Regeltext "
        "(page_class verwenden)",
    )


@pytest.mark.parametrize(
    "text",
    ["## A\n\n{: .x }", "## A\n\n  {: #id .x }  ", "{:.x}"],
)
def test_kramdown_line_forms_are_rejected(text):
    (problem,) = _problems(_data(text=text))
    assert problem.startswith("sections[0].text: ")


def test_inline_braces_are_no_kramdown_line():
    text = "## A\n\nDie Zeile `{: .x }` im Satz und {: kein Ende"
    parse_guideline_document(SOURCE, _data(text=text))


def test_page_class_needs_heading_as_first_line():
    problems = _problems(
        _data(text="Ohne Überschrift GEHEIMTEXT", page_class="x")
    )
    assert problems == (
        "sections[0].page_class: Eintrag ohne Überschrift",
    )


@pytest.mark.parametrize(
    "page_class", ["Groß", "1x", "a b", "a\nb", ""]
)
def test_invalid_page_class_names_field_path(page_class):
    problems = _problems(_data(page_class=page_class))
    assert problems == (
        "sections[0].page_class: "
        "ungültige Seitenklasse (erlaubt: a-z, 0-9, -)",
    )


def test_page_class_must_be_text():
    assert _problems(_data(page_class=7)) == (
        "sections[0].page_class: muss Text sein",
    )


def test_page_class_without_markup_is_accepted():
    document = parse_guideline_document(
        SOURCE, _data(page_class="policy-subtitle")
    )
    assert document.page_classes["common"] == "policy-subtitle"


def test_renderer_puts_class_line_after_heading_only():
    document = parse_guideline_document(
        SOURCE, _data(page_class="policy-subtitle")
    )
    page = render_guideline_documents((document,))[SOURCE.document]
    assert (
        "## Q0 common\n{: .policy-subtitle }\n\n- Q0:common\n\n"
        "## Q0 shared\n\n"
    ) in page
    assert page.count("{: ") == 2  # common und map-review (Fixture)


def test_handoff_block_never_carries_page_markup():
    document = parse_guideline_document(
        SOURCE, _data(page_class="policy-subtitle")
    )
    selected = select_guidelines((document,), "implement.write")
    block = render_guideline_block(selected)
    assert "## Q0 common\n\n- Q0:common" in block
    assert "{:" not in block


def test_fixture_entry_with_class_matches_generated_page():
    documents = tuple(
        parse_guideline_document(source, guideline_data(f"Q{i}"))
        for i, source in enumerate(SOURCES)
    )
    page = render_guideline_documents(documents)[SOURCE.document]
    assert "## Q0 map-review\n{: .policy-subtitle }\n\n" in page


def test_repository_pages_match_sources_and_keep_class_lines():
    assert sync_guideline_documents(REPO, check=True) == ()
    for document in load_guidelines(REPO):
        text = (REPO / document.source.document).read_text("utf-8")
        for section_id, text_of in document.sections:
            heading = text_of.split("\n", 1)[0]
            has_line = f"{heading}\n{{: ." in text
            assert has_line == (section_id in document.page_classes)
