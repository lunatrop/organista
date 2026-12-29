"""Tests for the Org-mode parser."""

from organista.org_parser import parse_org

SAMPLE_ORG = """#+TITLE: Weekly Notes
#+AUTHOR: Eugene
#+TODO: TODO NEXT | DONE

Introductory preamble line.

* TODO [#A] Buy groceries :errands:home:
  SCHEDULED: <2026-12-30 Wed>
  Milk, eggs, coffee.
** DONE Check pantry
* NEXT Read Org-mode manual :reading:
  DEADLINE: <2027-01-05 Tue>
"""


def test_parse_metadata_and_preamble() -> None:
    doc = parse_org(SAMPLE_ORG)
    assert doc.title == "Weekly Notes"
    assert doc.metadata["AUTHOR"] == "Eugene"
    assert doc.preamble == "Introductory preamble line."


def test_parse_headings_and_attributes() -> None:
    doc = parse_org(SAMPLE_ORG)
    assert len(doc.headings) == 3

    first = doc.headings[0]
    assert first.level == 1
    assert first.todo == "TODO"
    assert first.priority == "A"
    assert first.title == "Buy groceries"
    assert first.tags == ["errands", "home"]
    assert first.scheduled == "<2026-12-30 Wed>"
    assert "Milk, eggs, coffee." in first.body

    second = doc.headings[1]
    assert second.level == 2
    assert second.todo == "DONE"
    assert second.title == "Check pantry"

    third = doc.headings[2]
    assert third.todo == "NEXT"
    assert third.deadline == "<2027-01-05 Tue>"


def test_todos_and_tag_filters() -> None:
    doc = parse_org(SAMPLE_ORG)
    open_todos = doc.todos()
    assert [h.title for h in open_todos] == ["Buy groceries", "Read Org-mode manual"]

    all_todos = doc.todos(include_done=True)
    assert len(all_todos) == 3

    errands = doc.by_tag("errands")
    assert [h.title for h in errands] == ["Buy groceries"]
