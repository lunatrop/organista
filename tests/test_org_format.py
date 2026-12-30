"""Tests for Org-mode HTML formatting, Orgzly-style search, and viewport prefs."""

from __future__ import annotations

from datetime import date
from pathlib import Path

from organista.org_format import ViewportPrefsStore, render_org_html
from organista.org_parser import parse_org

RICH_ORG = """#+TITLE: Organista Spec
#+AUTHOR: Eugene
#+FILETAGS: :mobile:
#+TODO: TODO NEXT WAIT | DONE CANCELED

* TODO [#A] Ship parser :work:ARCHIVE:
  SCHEDULED: <2026-12-29 Tue>
  DEADLINE: <2026-12-28 Mon>
  :PROPERTIES:
  :ID: item-1
  :Owner: Alice
  :END:
  :LOGBOOK:
  - State "TODO" from "" [2026-12-27 Sun 10:00]
  :END:
  Check *bold*, /italic/, _under_, +strike+, ~my_var_name~, and =a_b_c=.
  Visit https://example.com/foo_bar_baz and [[https://orgmode.org][Org Mode]] or [[file:notes.org][Local]].
  Progress [1/2] and [100%] with <2026-12-30 Wed> and [2026-12-20 Sun].
  - [ ] Pending task
  - [X] Completed task
  - [-] Partial task
  - Term :: Definition line
  | Name  | Count |
  |-------+-------|
  | Alpha |    42 |
  | Beta  |   100 |
  #+BEGIN_SRC python
  print("hello_world")
  #+END_SRC
  #+BEGIN_QUOTE
  Quoted wisdom.
  #+END_QUOTE
**** Deep Child :sub:
     DEADLINE: <2027-01-02 Sat>
* DONE [#B] Finished item :home:
  CLOSED: [2026-12-28 Mon 11:00]
  DEADLINE: <2026-12-20 Sun>
* NEXT Review docs :reading:
  SCHEDULED: <2026-12-29 Tue>
  Search token alpha_beta and "two words" live here.
"""

TODAY = date(2026, 12, 29)


def test_render_rich_org_formatting_and_protection() -> None:
    doc = parse_org(RICH_ORG)
    result = render_org_html(doc, filename="spec.org", today=TODAY)
    html = result.html

    assert '<body class="wrap-on">' in html
    assert "Organista Spec" in html
    assert "todo-active" in html
    assert "todo-done" in html
    assert "todo-next" in html
    assert "prio-a" in html
    assert "prio-b" in html
    assert ":work:" in html
    assert "org-archived" in html

    # Overdue deadline highlighted on open task, NOT on DONE task
    assert 'class="org-plan plan-dead deadline-overdue">DEADLINE: &lt;2026-12-28 Mon&gt;' in html
    assert "DEADLINE: &lt;2026-12-20 Sun&gt;" in html
    assert 'deadline-overdue">DEADLINE: &lt;2026-12-20 Sun&gt;' not in html
    assert "CLOSED: [2026-12-28 Mon 11:00]" in html

    # Drawers folded by default when no search match is inside
    assert '<details class="org-drawer"><summary class="org-drawer-title">:PROPERTIES:</summary>' in html
    assert '<details class="org-drawer"><summary class="org-drawer-title">:LOGBOOK:</summary>' in html
    assert "org-props" in html

    # Table header and right-aligned numeric cell
    assert "<thead><tr><th>Name</th><th>Count</th></tr></thead>" in html
    assert '<td class="num">42</td>' in html

    # Checklists and description term
    assert "☐" in html
    assert "☑" in html
    assert "org-item-done" in html
    assert "▣" in html
    assert '<span class="org-desc-term">Term</span>' in html

    # Code and quote blocks
    assert '<div class="org-code-lang">python</div>' in html
    assert '<blockquote class="org-quote">Quoted wisdom.</blockquote>' in html

    # Emphasis and protection against mangling underscores in URLs and code spans
    assert "<strong>bold</strong>" in html
    assert "<em>italic</em>" in html
    assert "<u>under</u>" in html
    assert "<del>strike</del>" in html
    assert '<code class="org-inline-code">my_var_name</code>' in html
    assert '<code class="org-verbatim">a_b_c</code>' in html
    assert "<u>bar</u>" not in html
    assert 'href="https://example.com/foo_bar_baz"' in html
    assert 'href="https://orgmode.org"' in html
    assert 'class="org-internal-link"' in html
    assert "org-ts-active" in html
    assert "org-ts-inactive" in html
    assert '<span class="org-cookie">[1/2]</span>' in html
    assert '<span class="org-cookie org-cookie-done">[100%]</span>' in html

    # Skipped heading level (* -> ****) keeps Deep Child nested without dropping headings
    assert "Deep Child" in html
    assert "Finished item" in html
    assert "Review docs" in html


def test_word_wrap_class_and_prefs_store(tmp_path: Path) -> None:
    doc = parse_org(RICH_ORG)
    wrap_on = render_org_html(doc, word_wrap=True, today=TODAY)
    wrap_off = render_org_html(doc, word_wrap=False, today=TODAY)
    assert '<body class="wrap-on">' in wrap_on.html
    assert '<body class="wrap-off">' in wrap_off.html

    prefs = ViewportPrefsStore(config_dir=tmp_path)
    assert prefs.load_word_wrap() is True
    prefs.save_word_wrap(False)
    assert prefs.load_word_wrap() is False


def test_search_highlights_unfolds_drawers_and_handles_active_index() -> None:
    doc = parse_org(RICH_ORG)

    # Match inside folded :PROPERTIES: drawer auto-opens drawer
    prop_res = render_org_html(doc, search_query="Alice", fold_all=True, today=TODAY)
    assert prop_res.match_count == 1
    assert '<details class="org-drawer" open><summary class="org-drawer-title">:PROPERTIES:</summary>' in prop_res.html
    assert 'id="org-hit-0" class="org-hit org-hit-active"' in prop_res.html

    # Multiple hits + active match cycling
    multi_res = render_org_html(doc, search_query="alpha", active_match_index=1, today=TODAY)
    assert multi_res.match_count == 2
    assert multi_res.active_match_index == 1
    assert 'id="org-hit-1" class="org-hit org-hit-active"' in multi_res.html

    # Unclosed quote during live typing must not raise
    unclosed = render_org_html(doc, search_query='"two words', today=TODAY)
    assert unclosed.match_count == 1
    assert "org-hit-active" in unclosed.html


def test_orgzly_structured_queries_and_filter_mode() -> None:
    doc = parse_org(RICH_ORG)

    # State and negated state-type
    res_todo = render_org_html(doc, search_query="i.todo", filter_headings=True, today=TODAY)
    assert res_todo.matched_headings == 1
    assert res_todo.match_count == 1
    assert "Ship parser" in res_todo.html
    assert "Finished item" not in res_todo.html
    assert "org-hit-active-node" in res_todo.html

    res_not_done = render_org_html(doc, search_query=".it.done", filter_headings=True, today=TODAY)
    assert res_not_done.matched_headings == 3
    assert "Finished item" not in res_not_done.html

    res_not_todo = render_org_html(doc, search_query=".i.todo", filter_headings=True, today=TODAY)
    assert res_not_todo.matched_headings == 3
    assert '<span class="org-title">Ship parser</span>' not in res_not_todo.html
    assert '<div class="org-breadcrumb">Ship parser</div>' in res_not_todo.html

    # Inherited tag (t.work) vs own tag (tn.work) + ancestor breadcrumb
    res_inherited = render_org_html(doc, search_query="t.work", filter_headings=True, today=TODAY)
    assert res_inherited.matched_headings == 2
    assert "Deep Child" in res_inherited.html
    assert '<div class="org-breadcrumb">Ship parser</div>' in res_inherited.html

    res_own = render_org_html(doc, search_query="tn.work", filter_headings=True, today=TODAY)
    assert res_own.matched_headings == 1
    assert "Deep Child" not in res_own.html

    # Priority, scheduled today, overdue deadline, and OR
    res_prio = render_org_html(doc, search_query="p.a", filter_headings=True, today=TODAY)
    assert res_prio.matched_headings == 1
    assert "Ship parser" in res_prio.html

    res_today = render_org_html(doc, search_query="s.today", filter_headings=True, today=TODAY)
    assert res_today.matched_headings == 2

    res_overdue = render_org_html(doc, search_query="d.overdue", filter_headings=True, today=TODAY)
    assert res_overdue.matched_headings == 1
    assert "Ship parser" in res_overdue.html
    assert "Finished item" not in res_overdue.html

    res_or = render_org_html(
        doc,
        search_query="t.home OR t.reading",
        filter_headings=True,
        today=TODAY,
    )
    assert res_or.matched_headings == 2
    assert "Finished item" in res_or.html
    assert "Review docs" in res_or.html

    # Empty filter result shows clear message
    res_none = render_org_html(doc, search_query="zzznomatch", filter_headings=True, today=TODAY)
    assert res_none.matched_headings == 0
    assert "No headings match" in res_none.html


def test_headings_render_without_asterisks() -> None:
    doc = parse_org("* Top Level\n** Nested Heading\nBody text\n")
    html = render_org_html(doc, today=TODAY).html
    assert "org-stars" not in html
    assert '<div class="org-head-left"><span class="org-title">Top Level</span></div>' in html
    assert '<div class="org-head-left"><span class="org-title">Nested Heading</span></div>' in html
    assert "summary.org-summary .org-head-left::before" in html

