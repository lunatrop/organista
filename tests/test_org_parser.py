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


def test_custom_todo_keywords_with_fast_selection_and_done_states() -> None:
    text = """#+TODO: TODO(t) WAIT(w@/!) | DONE(d!) CANCELED(c@)
#+SEQ_TODO: REVIEW | ARCHIVED

* WAIT Blocked on API
* CANCELED Old plan
* REVIEW PR #12
* ARCHIVED Legacy doc
"""
    doc = parse_org(text)
    assert doc.todo_keywords == ("TODO", "WAIT", "REVIEW")
    assert doc.done_keywords == ("DONE", "CANCELED", "ARCHIVED")
    assert [h.title for h in doc.todos()] == ["Blocked on API", "PR #12"]
    assert [h.is_done_state for h in doc.headings] == [False, True, False, True]


def test_filetags_inheritance_ancestors_tab_tags_and_properties() -> None:
    text = """#+FILETAGS: :org:sync:

* Project Alpha\t:work:
  CLOSED: [2026-12-28 Mon 09:30]
  :PROPERTIES:
  :ID: alpha-123
  :Effort: 2h
  :END:
  Overview text.
** Subtask One :ios:
"""
    doc = parse_org(text)
    assert doc.filetags == ["org", "sync"]
    root, child = doc.headings
    assert root.tags == ["work"]
    assert root.inherited_tags == ["org", "sync"]
    assert root.all_tags == ["org", "sync", "work"]
    assert root.closed == "[2026-12-28 Mon 09:30]"
    assert root.properties == {"ID": "alpha-123", "EFFORT": "2h"}
    assert ":PROPERTIES:" in root.body
    assert ":ID: alpha-123" in root.body
    assert root.ancestors == []

    assert child.ancestors == ["Project Alpha"]
    assert child.inherited_tags == ["org", "sync", "work"]
    assert child.all_tags == ["org", "sync", "work", "ios"]
    assert [h.title for h in doc.by_tag("work", include_inherited=True)] == [
        "Project Alpha",
        "Subtask One",
    ]
    assert [h.title for h in doc.by_tag("work")] == ["Project Alpha"]


def test_stars_inside_src_and_example_blocks_are_not_headings() -> None:
    text = """* Real Heading
#+BEGIN_SRC python
* not a heading
print("hello")
#+END_SRC
#+BEGIN_EXAMPLE
** also not a heading
#+END_EXAMPLE
* Second Heading
"""
    doc = parse_org(text)
    assert [h.title for h in doc.headings] == ["Real Heading", "Second Heading"]
    assert "* not a heading" in doc.headings[0].body
    assert "** also not a heading" in doc.headings[0].body
