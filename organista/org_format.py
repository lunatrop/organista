"""Org-mode HTML formatter, Orgzly/Organice-inspired search, and viewport prefs."""

from __future__ import annotations

import html
import json
import os
import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from typing import Callable

from organista.org_parser import OrgDocument, OrgHeading

# --- Patterns ---

_ISO_DATE_RE = re.compile(r"(\d{4}-\d{2}-\d{2})")
_BRACKET_LINK_RE = re.compile(r"\[\[([^\[\]]+)\](?:\[([^\[\]]+)\])?\]")
_BARE_URL_RE = re.compile(r"(?<![\w@%:])((?:https?://|mailto:)[^\s<>\"\)\]]+)")
_CODE_SPAN_RE = re.compile(r"(?:^|(?<=[\s\-('\"{]))~([^~\n]+)~(?=$|[\s\-.,:!?;'\")}\[])")
_VERB_SPAN_RE = re.compile(r"(?:^|(?<=[\s\-('\"{]))=([^=\n]+)=(?=$|[\s\-.,:!?;'\")}\[])")
_ACTIVE_TS_RE = re.compile(r"<\d{4}-\d{2}-\d{2}[^>\n]*>")
_INACTIVE_TS_RE = re.compile(r"\[\d{4}-\d{2}-\d{2}[^\]\n]*\]")
_COOKIE_FRAC_RE = re.compile(r"\[(\d+)/(\d+)\]")
_COOKIE_PCT_RE = re.compile(r"\[(\d+)%\]")

_PRE = r"(?:^|(?<=[\s\-('\"{]))"
_POST = r"(?=$|[\s\-.,:!?;'\")}\[])"
_BOLD_RE = re.compile(rf"{_PRE}\*(\S(?:[^\n]*?\S)?)\*{_POST}")
_ITALIC_RE = re.compile(rf"{_PRE}/(\S(?:[^\n]*?\S)?)/{_POST}")
_UNDERLINE_RE = re.compile(rf"{_PRE}_(\S(?:[^\n]*?\S)?)_{_POST}")
_STRIKE_RE = re.compile(rf"{_PRE}\+(\S(?:[^\n]*?\S)?)\+{_POST}")

_DRAWER_START_RE = re.compile(r"^[ \t]*:([A-Za-z0-9_-]+):[ \t]*$")
_DRAWER_END_RE = re.compile(r"^[ \t]*:END:[ \t]*$", re.IGNORECASE)
_PROP_LINE_RE = re.compile(r"^[ \t]*:([A-Za-z0-9_+-]+):[ \t]*(.*?)[ \t]*$")
_BEGIN_BLOCK_RE = re.compile(r"^[ \t]*#\+BEGIN_(\w+)(?:[ \t]+(.*))?$", re.IGNORECASE)
_TABLE_LINE_RE = re.compile(r"^[ \t]*\|")
_TABLE_SEP_RE = re.compile(r"^[ \t]*\|[-+]+(?:[-+:|]*[-+])?\|[ \t]*$")
_LIST_ITEM_RE = re.compile(r"^([ \t]*)(?:([-+*])|(\d+[.)]))[ \t]+(.*)$")
_CHECKBOX_RE = re.compile(r"^\[([ Xx-])\](?:[ \t]+|$)(.*)$")
_DESC_TERM_RE = re.compile(r"^(.*?)[ \t]+::(?:[ \t]+(.*))?$")
_HR_RE = re.compile(r"^[ \t]*-{5,}[ \t]*$")
_COMMENT_RE = re.compile(r"^[ \t]*#(?!\+)(.*)$")
_NUMBER_RE = re.compile(r"^[+-]?\d+(?:[.,]\d+)?%?$")

_HTML_TAG_SPLIT_RE = re.compile(r"(<[^>]+>)")
_MARK_RE = re.compile(r'<mark class="org-hit">')
_EXTERNAL_SCHEMES = ("http://", "https://", "mailto:", "tel:", "sms:", "geo:")
_NEGATED_OP_RE = re.compile(r"^\.(?:i|it|t|tn|p|ps|s|d)\..+", re.IGNORECASE)
_DATE_EXPR_RE = re.compile(
    r"^(?:(eq|ne|lt|le|gt|ge)\.)?(today|yesterday|tomorrow|tom|(-?\d+)([dwmy]))$",
    re.IGNORECASE,
)


class ViewportPrefsStore:
    """Persists Org-mode viewport preferences in viewport_prefs.json."""

    def __init__(self, config_dir: str | Path | None = None) -> None:
        if config_dir is not None:
            self.config_dir = Path(os.path.expanduser(str(config_dir)))
        else:
            self.config_dir = Path(os.path.expanduser("~/.organista"))

    @property
    def prefs_file(self) -> Path:
        return self.config_dir / "viewport_prefs.json"

    def _load(self) -> dict[str, object]:
        if not self.prefs_file.exists():
            return {}
        try:
            payload = json.loads(self.prefs_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}
        return payload if isinstance(payload, dict) else {}

    def _save(self, payload: dict[str, object]) -> None:
        self.config_dir.mkdir(parents=True, exist_ok=True)
        self.prefs_file.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    def load_word_wrap(self, default: bool = True) -> bool:
        """Return saved word-wrap setting, or default when unset."""
        value = self._load().get("word_wrap")
        return value if isinstance(value, bool) else default

    def save_word_wrap(self, word_wrap: bool) -> None:
        """Persist the word-wrap toggle."""
        payload = self._load()
        payload["word_wrap"] = bool(word_wrap)
        self._save(payload)


@dataclass(frozen=True)
class OrgSearchResult:
    """Rendered HTML plus search match counts for an Org-mode document."""

    html: str
    match_count: int
    matched_headings: int
    total_headings: int
    active_match_index: int
    has_query: bool


# --- Search query parser & matcher ---

_Matcher = Callable[[OrgHeading, date], bool]


@dataclass
class _ParsedQuery:
    clauses: list[list[_Matcher]]
    highlight_terms: tuple[str, ...]
    has_query: bool


def _tokenize_query(query: str) -> list[str]:
    """Tokenize a search string supporting double quotes without crashing on unclosed quotes."""
    tokens: list[str] = []
    for match in re.finditer(r'"([^"]*)"|"([^"]*)$|([^\s"]+)', query):
        token = match.group(1)
        if token is None:
            token = match.group(2)
        if token is None:
            token = match.group(3)
        if token:
            tokens.append(token)
    return tokens


def _extract_iso_date(ts: str | None) -> date | None:
    if not ts:
        return None
    match = _ISO_DATE_RE.search(ts)
    if not match:
        return None
    try:
        return date.fromisoformat(match.group(1))
    except ValueError:
        return None


def _compare_dates(actual: date, op: str, target: date) -> bool:
    if op == "eq":
        return actual == target
    if op == "ne":
        return actual != target
    if op == "lt":
        return actual < target
    if op == "le":
        return actual <= target
    if op == "gt":
        return actual > target
    if op == "ge":
        return actual >= target
    return False


def _match_date_expr(ts: str | None, expr: str, today: date, is_done: bool) -> bool:
    expr_low = expr.strip().lower()
    if not expr_low:
        return True
    if expr_low in ("none", "no"):
        return ts is None
    if expr_low in ("any", "yes"):
        return ts is not None

    actual = _extract_iso_date(ts)
    if expr_low == "overdue":
        return actual is not None and actual < today and not is_done
    if expr_low == "past":
        return actual is not None and actual < today

    rel_match = _DATE_EXPR_RE.match(expr_low)
    if rel_match:
        if actual is None:
            return False
        explicit_op, word, num_str, unit = rel_match.groups()
        if num_str is not None and unit is not None:
            mult = {"d": 1, "w": 7, "m": 30, "y": 365}[unit.lower()]
            target = today + timedelta(days=int(num_str) * mult)
            op = explicit_op.lower() if explicit_op else "le"
        else:
            word_low = word.lower()
            if word_low == "today":
                target = today
                op = explicit_op.lower() if explicit_op else "eq"
            elif word_low == "yesterday":
                target = today - timedelta(days=1)
                op = explicit_op.lower() if explicit_op else "eq"
            else:
                target = today + timedelta(days=1)
                op = explicit_op.lower() if explicit_op else "le"
        return _compare_dates(actual, op, target)

    return ts is not None and expr_low in ts.lower()


def _heading_searchable_text(heading: OrgHeading) -> str:
    parts = [
        heading.todo or "",
        f"[#{heading.priority}]" if heading.priority else "",
        heading.title,
        " ".join(f":{tag}:" for tag in heading.all_tags),
        heading.scheduled or "",
        heading.deadline or "",
        heading.closed or "",
        " ".join(f"{k} {v}" for k, v in heading.properties.items()),
        heading.body,
    ]
    return "\n".join(parts).lower()


def _compile_token(token: str) -> tuple[_Matcher, str | None]:
    negated = False
    core = token
    if _NEGATED_OP_RE.match(core):
        negated = True
        core = core[1:]
    elif core.startswith("-") and len(core) > 1:
        negated = True
        core = core[1:]

    low = core.lower()
    highlight: str | None = None
    matcher: _Matcher | None = None

    if low.startswith(("i.", "todo:", "state:")):
        sep = "." if low.startswith("i.") else ":"
        state = core.split(sep, 1)[1].strip().upper()
        if state:
            matcher = lambda h, _t, s=state: (h.todo or "").upper() == s  # noqa: E731
    elif low.startswith("it."):
        kind = core[3:].strip().lower()
        if kind == "todo":
            matcher = lambda h, _t: h.todo is not None and not h.is_done_state  # noqa: E731
        elif kind == "done":
            matcher = lambda h, _t: h.is_done_state  # noqa: E731
        elif kind == "none":
            matcher = lambda h, _t: h.todo is None  # noqa: E731
    elif low.startswith(("t.", "tag:")):
        sep = "." if low.startswith("t.") else ":"
        tag = core.split(sep, 1)[1].strip().strip(":").lower()
        if tag:
            matcher = lambda h, _t, needle=tag: any(needle in t.lower() for t in h.all_tags)  # noqa: E731
    elif low.startswith("tn."):
        tag = core[3:].strip().strip(":").lower()
        if tag:
            matcher = lambda h, _t, needle=tag: any(needle in t.lower() for t in h.tags)  # noqa: E731
    elif re.fullmatch(r":[\w@#%-]+:", core):
        tag = core.strip(":").lower()
        matcher = lambda h, _t, needle=tag: any(needle in t.lower() for t in h.all_tags)  # noqa: E731
    elif low.startswith(("p.", "ps.", "prio:")):
        sep = ":" if low.startswith("prio:") else "."
        prio = core.split(sep, 1)[1].strip().upper()
        if prio == "NONE":
            matcher = lambda h, _t: h.priority is None  # noqa: E731
        elif prio:
            matcher = lambda h, _t, target=prio: (h.priority or "").upper() == target  # noqa: E731
    elif re.fullmatch(r"\[#[A-Za-z]\]", core):
        prio = core[2].upper()
        matcher = lambda h, _t, target=prio: (h.priority or "").upper() == target  # noqa: E731
    elif low.startswith(("s.", "sched:")):
        sep = "." if low.startswith("s.") else ":"
        expr = core.split(sep, 1)[1]
        matcher = lambda h, today, e=expr: _match_date_expr(h.scheduled, e, today, h.is_done_state)  # noqa: E731
    elif low.startswith(("d.", "dead:")):
        sep = "." if low.startswith("d.") else ":"
        expr = core.split(sep, 1)[1]
        matcher = lambda h, today, e=expr: _match_date_expr(h.deadline, e, today, h.is_done_state)  # noqa: E731

    if matcher is None:
        needle = low
        matcher = lambda h, _t, q=needle: q in _heading_searchable_text(h)  # noqa: E731
        if not negated and core:
            highlight = core

    if negated:
        base_matcher = matcher
        return (lambda h, today, fn=base_matcher: not fn(h, today)), None
    return matcher, highlight


def _parse_search_query(query: str) -> _ParsedQuery:
    tokens = _tokenize_query(query.strip())
    if not tokens:
        return _ParsedQuery(clauses=[], highlight_terms=(), has_query=False)

    clauses: list[list[_Matcher]] = [[]]
    highlight_terms: list[str] = []
    seen_terms: set[str] = set()

    for token in tokens:
        low = token.lower()
        if low == "or":
            if clauses[-1]:
                clauses.append([])
            continue
        if low == "and":
            continue
        matcher, term = _compile_token(token)
        clauses[-1].append(matcher)
        if term is not None and term.lower() not in seen_terms:
            seen_terms.add(term.lower())
            highlight_terms.append(term)

    clauses = [clause for clause in clauses if clause]
    if not clauses:
        return _ParsedQuery(clauses=[], highlight_terms=(), has_query=False)
    return _ParsedQuery(clauses=clauses, highlight_terms=tuple(highlight_terms), has_query=True)


def _heading_matches(heading: OrgHeading, parsed: _ParsedQuery, today: date) -> bool:
    if not parsed.has_query:
        return False
    return any(all(fn(heading, today) for fn in clause) for clause in parsed.clauses)


# --- Highlighting & inline formatting ---


def _build_highlight_re(terms: tuple[str, ...]) -> re.Pattern[str] | None:
    if not terms:
        return None
    ordered = sorted(terms, key=len, reverse=True)
    return re.compile("(" + "|".join(re.escape(t) for t in ordered) + ")", re.IGNORECASE)


def _highlight_text_node(raw_text: str, pattern: re.Pattern[str] | None) -> str:
    if pattern is None or not raw_text:
        return html.escape(raw_text, quote=False)
    out: list[str] = []
    pos = 0
    for match in pattern.finditer(raw_text):
        if match.start() > pos:
            out.append(html.escape(raw_text[pos : match.start()], quote=False))
        out.append(f'<mark class="org-hit">{html.escape(match.group(0), quote=False)}</mark>')
        pos = match.end()
    if pos < len(raw_text):
        out.append(html.escape(raw_text[pos:], quote=False))
    return "".join(out)


def _highlight_html_fragment(fragment: str, pattern: re.Pattern[str] | None) -> str:
    """Wrap search matches inside text nodes only, preserving HTML tags and attributes."""
    if pattern is None or not fragment:
        return fragment
    parts = _HTML_TAG_SPLIT_RE.split(fragment)
    result: list[str] = []
    for part in parts:
        if not part:
            continue
        if part.startswith("<") and part.endswith(">"):
            result.append(part)
        else:
            unescaped = html.unescape(part)
            result.append(_highlight_text_node(unescaped, pattern))
    return "".join(result)


def _format_inline(text: str, highlight_re: re.Pattern[str] | None = None) -> str:
    """Format Org inline links, code, timestamps, cookies, and emphasis safely to HTML."""
    sanitized = text.replace("\x00", "")
    tokens: list[str] = []

    def _stash(markup: str) -> str:
        idx = len(tokens)
        tokens.append(markup)
        return f"\x00ORGTOK{idx}\x00"

    def _replace_bracket_link(match: re.Match[str]) -> str:
        target = match.group(1).strip()
        label = (match.group(2) or target).strip()
        esc_label = html.escape(label, quote=False)
        if target.lower().startswith(_EXTERNAL_SCHEMES):
            esc_url = html.escape(target, quote=True)
            return _stash(
                f'<a class="org-link" href="{esc_url}" onclick="event.stopPropagation();">'
                f"{esc_label}</a>"
            )
        esc_target = html.escape(target, quote=True)
        return _stash(f'<span class="org-internal-link" title="{esc_target}">{esc_label}</span>')

    def _replace_bare_url(match: re.Match[str]) -> str:
        raw_url = match.group(1)
        trimmed = raw_url.rstrip(".,;:!?")
        suffix = raw_url[len(trimmed) :]
        esc_url = html.escape(trimmed, quote=True)
        esc_label = html.escape(trimmed, quote=False)
        return (
            _stash(
                f'<a class="org-link" href="{esc_url}" onclick="event.stopPropagation();">'
                f"{esc_label}</a>"
            )
            + suffix
        )

    def _replace_code(match: re.Match[str]) -> str:
        return _stash(f'<code class="org-inline-code">{html.escape(match.group(1), quote=False)}</code>')

    def _replace_verbatim(match: re.Match[str]) -> str:
        return _stash(f'<code class="org-verbatim">{html.escape(match.group(1), quote=False)}</code>')

    def _replace_active_ts(match: re.Match[str]) -> str:
        return _stash(f'<span class="org-ts org-ts-active">{html.escape(match.group(0), quote=False)}</span>')

    def _replace_inactive_ts(match: re.Match[str]) -> str:
        return _stash(
            f'<span class="org-ts org-ts-inactive">{html.escape(match.group(0), quote=False)}</span>'
        )

    def _replace_cookie_frac(match: re.Match[str]) -> str:
        done_num = int(match.group(1))
        total_num = int(match.group(2))
        cls = "org-cookie org-cookie-done" if total_num > 0 and done_num >= total_num else "org-cookie"
        return _stash(f'<span class="{cls}">{html.escape(match.group(0), quote=False)}</span>')

    def _replace_cookie_pct(match: re.Match[str]) -> str:
        pct = int(match.group(1))
        cls = "org-cookie org-cookie-done" if pct >= 100 else "org-cookie"
        return _stash(f'<span class="{cls}">{html.escape(match.group(0), quote=False)}</span>')

    # Protect links, code, timestamps, and cookies before running emphasis rules.
    working = _BRACKET_LINK_RE.sub(_replace_bracket_link, sanitized)
    working = _BARE_URL_RE.sub(_replace_bare_url, working)
    working = _CODE_SPAN_RE.sub(_replace_code, working)
    working = _VERB_SPAN_RE.sub(_replace_verbatim, working)
    working = _ACTIVE_TS_RE.sub(_replace_active_ts, working)
    working = _INACTIVE_TS_RE.sub(_replace_inactive_ts, working)
    working = _COOKIE_FRAC_RE.sub(_replace_cookie_frac, working)
    working = _COOKIE_PCT_RE.sub(_replace_cookie_pct, working)

    # Escape remaining text (preserving quotes so emphasis boundaries match raw punctuation).
    escaped = html.escape(working, quote=False)

    # Apply Orgzly boundary-aware emphasis.
    escaped = _BOLD_RE.sub(r"<strong>\1</strong>", escaped)
    escaped = _ITALIC_RE.sub(r"<em>\1</em>", escaped)
    escaped = _UNDERLINE_RE.sub(r"<u>\1</u>", escaped)
    escaped = _STRIKE_RE.sub(r"<del>\1</del>", escaped)

    for idx, markup in enumerate(tokens):
        escaped = escaped.replace(f"\x00ORGTOK{idx}\x00", markup)

    return _highlight_html_fragment(escaped, highlight_re)


# --- Body block renderer ---


def _render_table(rows: list[str], highlight_re: re.Pattern[str] | None) -> str:
    parsed_rows: list[list[str] | None] = []
    for line in rows:
        if _TABLE_SEP_RE.match(line):
            parsed_rows.append(None)
            continue
        stripped = line.strip()
        if stripped.startswith("|"):
            stripped = stripped[1:]
        if stripped.endswith("|"):
            stripped = stripped[:-1]
        cells = [cell.strip() for cell in stripped.split("|")]
        parsed_rows.append(cells)

    header_rows: list[list[str]] = []
    body_rows: list[list[str]] = []
    saw_header_sep = False
    pending: list[list[str]] = []

    for row in parsed_rows:
        if row is None:
            if not saw_header_sep and pending:
                header_rows = pending
                pending = []
                saw_header_sep = True
            continue
        if saw_header_sep:
            body_rows.append(row)
        else:
            pending.append(row)
    if pending:
        body_rows.extend(pending)

    parts = ['<div class="org-table-wrap"><table class="org-table">']
    if header_rows:
        parts.append("<thead>")
        for row in header_rows:
            cells_html = "".join(
                f"<th>{_format_inline(cell, highlight_re)}</th>" for cell in row
            )
            parts.append(f"<tr>{cells_html}</tr>")
        parts.append("</thead>")
    if body_rows:
        parts.append("<tbody>")
        for row in body_rows:
            cells_out: list[str] = []
            for cell in row:
                cls = ' class="num"' if _NUMBER_RE.match(cell) else ""
                cells_out.append(f"<td{cls}>{_format_inline(cell, highlight_re)}</td>")
            parts.append(f"<tr>{''.join(cells_out)}</tr>")
        parts.append("</tbody>")
    parts.append("</table></div>")
    return "".join(parts)


def _render_list_block(lines: list[str], highlight_re: re.Pattern[str] | None) -> str:
    """Render nested Org unordered, ordered, checkbox, and description lists."""
    html_parts: list[str] = []
    stack: list[tuple[int, str]] = []  # (indent_len, tag_name)

    def _close_to(target_indent: int) -> None:
        while stack and stack[-1][0] > target_indent:
            _ind, tag = stack.pop()
            html_parts.append(f"</li></{tag}>")

    for line in lines:
        match = _LIST_ITEM_RE.match(line)
        if not match:
            continue
        indent_str, bullet, ordered, content = match.groups()
        indent = len(indent_str.expandtabs(4))
        tag = "ol" if ordered else "ul"

        if not stack:
            stack.append((indent, tag))
            html_parts.append(f"<{tag} class=\"org-list\">")
        elif indent > stack[-1][0]:
            stack.append((indent, tag))
            html_parts.append(f"<{tag} class=\"org-list\">")
        else:
            _close_to(indent)
            if stack and stack[-1][0] == indent:
                if stack[-1][1] != tag:
                    _ind, prev_tag = stack.pop()
                    html_parts.append(f"</li></{prev_tag}>")
                    stack.append((indent, tag))
                    html_parts.append(f"<{tag} class=\"org-list\">")
                else:
                    html_parts.append("</li>")
            else:
                stack.append((indent, tag))
                html_parts.append(f"<{tag} class=\"org-list\">")

        cb_match = _CHECKBOX_RE.match(content)
        if cb_match:
            state, rest = cb_match.groups()
            if state in ("X", "x"):
                badge = '<span class="org-cb org-cb-done">☑</span>'
                item_cls = ' class="org-li-cb org-item-done"'
            elif state == "-":
                badge = '<span class="org-cb org-cb-partial">▣</span>'
                item_cls = ' class="org-li-cb"'
            else:
                badge = '<span class="org-cb">☐</span>'
                item_cls = ' class="org-li-cb"'
            body_html = f"{badge} {_format_inline(rest, highlight_re)}"
            html_parts.append(f"<li{item_cls}>{body_html}")
        else:
            desc_match = _DESC_TERM_RE.match(content)
            if bullet and desc_match and desc_match.group(1).strip():
                term, desc = desc_match.groups()
                term_html = _format_inline(term.strip(), highlight_re)
                desc_html = _format_inline(desc or "", highlight_re)
                html_parts.append(
                    f'<li><span class="org-desc-term">{term_html}</span>'
                    f'{(" " + desc_html) if desc_html else ""}'
                )
            else:
                html_parts.append(f"<li>{_format_inline(content, highlight_re)}")

    while stack:
        _ind, tag = stack.pop()
        html_parts.append(f"</li></{tag}>")

    return "".join(html_parts)


def _render_drawer(name: str, body_lines: list[str], highlight_re: re.Pattern[str] | None) -> str:
    upper = name.upper()
    if upper == "PROPERTIES":
        rows_html: list[str] = []
        for raw in body_lines:
            prop_match = _PROP_LINE_RE.match(raw)
            if prop_match:
                key, val = prop_match.groups()
                rows_html.append(
                    f"<tr><th>{_highlight_text_node(key, highlight_re)}</th>"
                    f"<td>{_format_inline(val, highlight_re)}</td></tr>"
                )
            elif raw.strip():
                rows_html.append(
                    f'<tr><td colspan="2">{_format_inline(raw.strip(), highlight_re)}</td></tr>'
                )
        inner = f'<table class="org-props">{"".join(rows_html)}</table>'
    else:
        inner_lines = [_format_inline(line, highlight_re) for line in body_lines]
        inner = f'<div class="org-drawer-lines">{"<br>".join(inner_lines)}</div>'

    is_open = '<mark class="org-hit">' in inner
    open_attr = " open" if is_open else ""
    label = f":{html.escape(name, quote=False)}:"
    return (
        f'<details class="org-drawer"{open_attr}>'
        f'<summary class="org-drawer-title">{label}</summary>'
        f'<div class="org-drawer-body">{inner}</div></details>'
    )


def _render_body_blocks(body: str, highlight_re: re.Pattern[str] | None) -> str:
    """Render an Org heading body or document preamble into structured HTML blocks."""
    if not body:
        return ""
    lines = body.splitlines()
    out: list[str] = []
    idx = 0
    total = len(lines)

    while idx < total:
        line = lines[idx]

        if not line.strip():
            out.append('<div class="org-spacer"></div>')
            idx += 1
            continue

        # Drawers (:PROPERTIES:, :LOGBOOK:, custom drawers)
        drawer_match = _DRAWER_START_RE.match(line)
        if drawer_match and drawer_match.group(1).upper() != "END":
            drawer_name = drawer_match.group(1)
            end_idx = None
            for scan in range(idx + 1, total):
                if _DRAWER_END_RE.match(lines[scan]):
                    end_idx = scan
                    break
            if end_idx is not None:
                out.append(_render_drawer(drawer_name, lines[idx + 1 : end_idx], highlight_re))
                idx = end_idx + 1
                continue

        # #+BEGIN_... blocks
        block_match = _BEGIN_BLOCK_RE.match(line)
        if block_match:
            block_kind = block_match.group(1).upper()
            block_args = (block_match.group(2) or "").strip()
            end_re = re.compile(rf"^[ \t]*#\+END_{re.escape(block_kind)}\b", re.IGNORECASE)
            end_idx = None
            for scan in range(idx + 1, total):
                if end_re.match(lines[scan]):
                    end_idx = scan
                    break
            if end_idx is not None:
                inner_lines = lines[idx + 1 : end_idx]
                inner_text = "\n".join(inner_lines)
                if block_kind in ("SRC", "EXAMPLE"):
                    lang = block_args.split()[0] if block_args else block_kind.lower()
                    header_html = f'<div class="org-code-lang">{html.escape(lang, quote=False)}</div>'
                    code_html = _highlight_text_node(inner_text, highlight_re)
                    out.append(
                        f'<div class="org-code-card">{header_html}'
                        f'<pre class="org-code"><code>{code_html}</code></pre></div>'
                    )
                elif block_kind == "QUOTE":
                    q_html = "<br>".join(_format_inline(ln.strip(), highlight_re) for ln in inner_lines)
                    out.append(f'<blockquote class="org-quote">{q_html}</blockquote>')
                elif block_kind == "VERSE":
                    v_html = "\n".join(_format_inline(ln, highlight_re) for ln in inner_lines)
                    out.append(f'<pre class="org-verse">{v_html}</pre>')
                elif block_kind == "CENTER":
                    c_html = "<br>".join(_format_inline(ln.strip(), highlight_re) for ln in inner_lines)
                    out.append(f'<div class="org-center">{c_html}</div>')
                elif block_kind == "COMMENT":
                    c_html = _render_drawer("COMMENT", inner_lines, highlight_re)
                    out.append(c_html)
                else:
                    label_html = html.escape(block_kind.title(), quote=False)
                    b_html = "<br>".join(_format_inline(ln.strip(), highlight_re) for ln in inner_lines)
                    out.append(
                        f'<div class="org-callout">'
                        f'<div class="org-callout-title">{label_html}</div>{b_html}</div>'
                    )
                idx = end_idx + 1
                continue

        # Org tables
        if _TABLE_LINE_RE.match(line):
            table_lines: list[str] = []
            while idx < total and _TABLE_LINE_RE.match(lines[idx]):
                table_lines.append(lines[idx])
                idx += 1
            out.append(_render_table(table_lines, highlight_re))
            continue

        # Lists & checklists
        if _LIST_ITEM_RE.match(line):
            list_lines: list[str] = []
            while idx < total and _LIST_ITEM_RE.match(lines[idx]):
                list_lines.append(lines[idx])
                idx += 1
            out.append(_render_list_block(list_lines, highlight_re))
            continue

        # Horizontal rule
        if _HR_RE.match(line):
            out.append('<hr class="org-hr">')
            idx += 1
            continue

        # Comment line (# ... but not #+KEYWORD:)
        if _COMMENT_RE.match(line):
            out.append(f'<div class="org-comment">{_format_inline(line, highlight_re)}</div>')
            idx += 1
            continue

        # Regular text line (preserves original Org line breaks)
        out.append(f'<div class="org-text">{_format_inline(line, highlight_re)}</div>')
        idx += 1

    return "".join(out)


# --- Outline tree & heading rendering ---


@dataclass
class _TreeNode:
    heading: OrgHeading
    children: list[_TreeNode] = field(default_factory=list)
    body_html: str = ""
    head_html: str = ""
    self_matches: bool = False
    subtree_has_match: bool = False


def _todo_css_class(todo: str, is_done: bool) -> str:
    upper = todo.upper()
    if upper in ("CANCELED", "CANCELLED"):
        return "todo-cancel"
    if is_done:
        return "todo-done"
    if upper == "NEXT":
        return "todo-next"
    if upper in ("WAITING", "WAIT", "HOLD"):
        return "todo-wait"
    return "todo-active"


def _render_heading_header(
    heading: OrgHeading,
    today: date,
    highlight_re: re.Pattern[str] | None,
    show_breadcrumb: bool = False,
) -> str:
    stars_text = "*" * heading.level
    parts = [f'<span class="org-stars">{stars_text}</span>']

    if heading.todo:
        todo_cls = _todo_css_class(heading.todo, heading.is_done_state)
        parts.append(
            f'<span class="org-todo {todo_cls}">'
            f"{_highlight_text_node(heading.todo, highlight_re)}</span>"
        )

    if heading.priority:
        prio_cls = f"prio-{heading.priority.lower()}" if heading.priority in ("A", "B", "C") else "prio-other"
        parts.append(
            f'<span class="org-prio {prio_cls}">[#{html.escape(heading.priority, quote=False)}]</span>'
        )

    title_html = _format_inline(heading.title, highlight_re)
    title_cls = "org-title org-title-done" if heading.is_done_state else "org-title"
    parts.append(f'<span class="{title_cls}">{title_html}</span>')

    tags_html = ""
    if heading.tags:
        pills = "".join(
            f'<span class="org-tag">:{_highlight_text_node(tag, highlight_re)}:</span>'
            for tag in heading.tags
        )
        tags_html = f'<span class="org-tags">{pills}</span>'

    planning_parts: list[str] = []
    if heading.scheduled:
        s_date = _extract_iso_date(heading.scheduled)
        cls = "org-plan plan-sched"
        if s_date is not None and s_date < today and not heading.is_done_state:
            cls += " plan-overdue"
        planning_parts.append(
            f'<span class="{cls}">SCHEDULED: {_highlight_text_node(heading.scheduled, highlight_re)}</span>'
        )
    if heading.deadline:
        d_date = _extract_iso_date(heading.deadline)
        cls = "org-plan plan-dead"
        if d_date is not None and d_date < today and not heading.is_done_state:
            cls += " deadline-overdue"
        planning_parts.append(
            f'<span class="{cls}">DEADLINE: {_highlight_text_node(heading.deadline, highlight_re)}</span>'
        )
    if heading.closed:
        planning_parts.append(
            f'<span class="org-plan plan-closed">CLOSED: {_highlight_text_node(heading.closed, highlight_re)}</span>'
        )

    breadcrumb_html = ""
    if show_breadcrumb and heading.ancestors:
        trail = " › ".join(html.escape(anc, quote=False) for anc in heading.ancestors)
        breadcrumb_html = f'<div class="org-breadcrumb">{trail}</div>'

    planning_html = (
        f'<div class="org-planning">{"".join(planning_parts)}</div>' if planning_parts else ""
    )
    return (
        f"{breadcrumb_html}"
        f'<div class="org-summary-main">'
        f'<div class="org-head-left">{"".join(parts)}</div>{tags_html}'
        f"</div>{planning_html}"
    )


def _build_outline_tree(headings: list[OrgHeading]) -> list[_TreeNode]:
    roots: list[_TreeNode] = []
    stack: list[_TreeNode] = []
    for heading in headings:
        node = _TreeNode(heading=heading)
        while stack and stack[-1].heading.level >= heading.level:
            stack.pop()
        if stack:
            stack[-1].children.append(node)
        else:
            roots.append(node)
        stack.append(node)
    return roots


def _annotate_matches(node: _TreeNode, parsed: _ParsedQuery, today: date, highlight_re: re.Pattern[str] | None) -> int:
    node.head_html = _render_heading_header(node.heading, today, highlight_re, show_breadcrumb=False)
    node.body_html = _render_body_blocks(node.heading.body, highlight_re)
    self_hit = _heading_matches(node.heading, parsed, today)
    if highlight_re is not None and (
        '<mark class="org-hit">' in node.head_html or '<mark class="org-hit">' in node.body_html
    ):
        self_hit = True
    node.self_matches = self_hit

    child_matched_count = 0
    child_has_match = False
    for child in node.children:
        child_matched_count += _annotate_matches(child, parsed, today, highlight_re)
        if child.subtree_has_match:
            child_has_match = True

    node.subtree_has_match = node.self_matches or child_has_match
    return child_matched_count + (1 if node.self_matches else 0)


def _render_tree_node(
    node: _TreeNode,
    fold_all: bool,
    has_query: bool,
    mark_match_nodes: bool,
) -> str:
    lvl = min(max(node.heading.level, 1), 6)
    classes = ["org-node", f"level-{lvl}"]
    if "ARCHIVE" in node.heading.all_tags:
        classes.append("org-archived")
    node_attr = ' data-match-node="1"' if (mark_match_nodes and node.self_matches) else ""
    if node.self_matches:
        classes.append("org-node-matched")

    has_content = bool(node.body_html or node.children)
    if not has_content:
        classes.append("org-leaf")
        return f'<div class="{" ".join(classes)}"{node_attr}><div class="org-summary org-leaf-head">{node.head_html}</div></div>'

    should_open = (not fold_all) or (has_query and node.subtree_has_match)
    open_attr = " open" if should_open else ""
    children_html = "".join(
        _render_tree_node(child, fold_all=fold_all, has_query=has_query, mark_match_nodes=mark_match_nodes)
        for child in node.children
    )
    body_wrap = f'<div class="org-body">{node.body_html}</div>' if node.body_html else ""
    children_wrap = f'<div class="org-children">{children_html}</div>' if children_html else ""
    return (
        f'<details class="{" ".join(classes)}"{node_attr}{open_attr}>'
        f'<summary class="org-summary">{node.head_html}</summary>'
        f"{body_wrap}{children_wrap}</details>"
    )


def _apply_active_marks(
    content_html: str,
    active_match_index: int,
    has_highlight_terms: bool,
) -> tuple[str, int, int]:
    """Number <mark class='org-hit'> hits (or matched nodes) and mark the active index."""
    if has_highlight_terms:
        hits = list(_MARK_RE.finditer(content_html))
        total = len(hits)
        if total == 0:
            return content_html, 0, 0
        clamped = active_match_index % total
        counter = [0]

        def _num_mark(_match: re.Match[str]) -> str:
            idx = counter[0]
            counter[0] += 1
            if idx == clamped:
                return f'<mark id="org-hit-{idx}" class="org-hit org-hit-active" data-hit="{idx}">'
            return f'<mark class="org-hit" data-hit="{idx}">'

        return _MARK_RE.sub(_num_mark, content_html), total, clamped

    node_re = re.compile(r' data-match-node="1"')
    nodes = list(node_re.finditer(content_html))
    total = len(nodes)
    if total == 0:
        return content_html, 0, 0
    clamped = active_match_index % total
    counter = [0]

    def _num_node(_match: re.Match[str]) -> str:
        idx = counter[0]
        counter[0] += 1
        if idx == clamped:
            return f' id="org-hit-{idx}" data-match-node="{idx}" data-active-node="1"'
        return f' data-match-node="{idx}"'

    updated = node_re.sub(_num_node, content_html)
    # Attach visual active class to the active node element.
    updated = re.sub(
        r'class="([^"]+)"(\s+id="org-hit-\d+"\s+data-match-node="\d+"\s+data-active-node="1")',
        r'class="\1 org-hit-active-node"\2',
        updated,
        count=1,
    )
    return updated, total, clamped


_VIEWPORT_CSS = """
* { box-sizing: border-box; }
html, body {
  margin: 0;
  padding: 0;
  background: #ffffff;
  color: #1f2937;
  font-family: -apple-system, BlinkMacSystemFont, "Helvetica Neue", Helvetica, Arial, sans-serif;
  font-size: 14px;
  line-height: 1.5;
  -webkit-text-size-adjust: 100%;
}
#org-root {
  padding: 10px 12px 32px 12px;
}
body.wrap-on {
  overflow-x: hidden;
}
body.wrap-on .org-text,
body.wrap-on .org-title,
body.wrap-on .org-summary-main,
body.wrap-on .org-list li,
body.wrap-on .org-code,
body.wrap-on .org-verse,
body.wrap-on .org-drawer-lines,
body.wrap-on .org-quote,
body.wrap-on .org-callout {
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  word-break: break-word;
}
body.wrap-on .org-table td,
body.wrap-on .org-table th {
  white-space: normal;
  word-break: break-word;
}
body.wrap-off {
  overflow-x: auto;
  -webkit-overflow-scrolling: touch;
}
body.wrap-off #org-root {
  display: inline-block;
  min-width: 100%;
}
body.wrap-off .org-text,
body.wrap-off .org-code,
body.wrap-off .org-verse,
body.wrap-off .org-drawer-lines,
body.wrap-off .org-comment {
  white-space: pre;
}
body.wrap-off .org-summary-main,
body.wrap-off .org-title,
body.wrap-off .org-list li,
body.wrap-off .org-table td,
body.wrap-off .org-table th {
  white-space: nowrap;
}
.org-doc-header {
  border-bottom: 2px solid #e5e7eb;
  padding-bottom: 8px;
  margin-bottom: 10px;
}
.org-doc-title {
  margin: 0;
  font-size: 20px;
  font-weight: 700;
  color: #111827;
}
.org-doc-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: 5px;
  font-size: 11px;
  color: #6b7280;
}
.org-meta-chip {
  background: #f3f4f6;
  border: 1px solid #e5e7eb;
  border-radius: 4px;
  padding: 1px 6px;
}
.org-preamble {
  margin-bottom: 10px;
  padding-bottom: 6px;
  border-bottom: 1px dashed #e5e7eb;
}
.org-node {
  margin: 5px 0;
  border-left: 3px solid #cbd5e1;
  padding-left: 7px;
}
.org-node.level-1 { border-left-color: #1a56db; }
.org-node.level-2 { border-left-color: #0f766e; }
.org-node.level-3 { border-left-color: #6d28d9; }
.org-node.level-4 { border-left-color: #475569; }
.org-node.level-5 { border-left-color: #64748b; }
.org-node.level-6 { border-left-color: #94a3b8; }
.org-children {
  margin-left: 6px;
}
.org-summary {
  list-style: none;
  cursor: pointer;
  padding: 4px 4px 3px 2px;
  border-radius: 4px;
}
.org-summary::-webkit-details-marker {
  display: none;
}
details.org-node > summary.org-summary .org-stars::before {
  content: "▸ ";
  font-size: 11px;
  color: #64748b;
}
details.org-node[open] > summary.org-summary .org-stars::before {
  content: "▾ ";
}
.org-leaf-head {
  padding-left: 12px;
}
.org-summary-main {
  display: flex;
  justify-content: space-between;
  align-items: baseline;
  gap: 8px;
}
.org-head-left {
  min-width: 0;
  flex: 1 1 auto;
}
.org-stars {
  color: #94a3b8;
  font-family: Menlo, "Courier New", monospace;
  font-size: 12px;
  margin-right: 4px;
}
.org-node.level-1 > .org-summary .org-title,
.org-node.level-1 > div > .org-summary-main .org-title {
  font-size: 16px;
  font-weight: 700;
  color: #1e3a8a;
}
.org-node.level-2 > .org-summary .org-title,
.org-node.level-2 > div > .org-summary-main .org-title {
  font-size: 15px;
  font-weight: 700;
  color: #115e59;
}
.org-node.level-3 > .org-summary .org-title,
.org-node.level-3 > div > .org-summary-main .org-title {
  font-size: 14px;
  font-weight: 600;
  color: #5b21b6;
}
.org-title {
  font-weight: 600;
  color: #1f2937;
}
.org-title-done {
  color: #6b7280;
  text-decoration: line-through;
}
.org-archived {
  opacity: 0.58;
}
.org-todo {
  display: inline-block;
  font-size: 10px;
  font-weight: 700;
  letter-spacing: 0.03em;
  padding: 1px 5px;
  border-radius: 4px;
  margin-right: 5px;
  vertical-align: middle;
}
.todo-active { color: #c2410c; background: #ffedd5; border: 1px solid #fdba74; }
.todo-next { color: #1d4ed8; background: #dbeafe; border: 1px solid #93c5fd; }
.todo-wait { color: #6d28d9; background: #ede9fe; border: 1px solid #c4b5fd; }
.todo-done { color: #15803d; background: #dcfce7; border: 1px solid #86efac; }
.todo-cancel { color: #475569; background: #e2e8f0; border: 1px solid #cbd5e1; }
.org-prio {
  display: inline-block;
  font-size: 11px;
  font-weight: 700;
  font-family: Menlo, "Courier New", monospace;
  padding: 0 4px;
  border-radius: 3px;
  margin-right: 5px;
}
.prio-a { color: #b91c1c; background: #fee2e2; }
.prio-b { color: #b45309; background: #fef3c7; }
.prio-c { color: #475569; background: #f1f5f9; }
.prio-other { color: #374151; background: #f3f4f6; }
.org-tags {
  flex: 0 0 auto;
  text-align: right;
}
.org-tag {
  display: inline-block;
  font-size: 10px;
  color: #475569;
  background: #f1f5f9;
  border: 1px solid #cbd5e1;
  border-radius: 10px;
  padding: 0 6px;
  margin-left: 3px;
}
.org-planning {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
  margin-top: 3px;
  padding-left: 2px;
}
.org-plan {
  display: inline-block;
  font-size: 11px;
  font-family: Menlo, "Courier New", monospace;
  padding: 1px 6px;
  border-radius: 4px;
  border: 1px solid #e5e7eb;
  background: #f8fafc;
  color: #475569;
}
.plan-sched { color: #0369a1; background: #e0f2fe; border-color: #bae6fd; }
.plan-dead { color: #9a3412; background: #fff7ed; border-color: #fed7aa; }
.deadline-overdue, .plan-overdue {
  color: #b91c1c;
  background: #fee2e2;
  border-color: #fca5a5;
  font-weight: 700;
}
.plan-closed { color: #4b5563; background: #f3f4f6; }
.org-breadcrumb {
  font-size: 11px;
  color: #6b7280;
  margin-bottom: 2px;
}
.org-body {
  padding: 3px 0 6px 8px;
}
.org-text {
  margin: 1px 0;
}
.org-spacer {
  height: 7px;
}
.org-comment {
  color: #9a3412;
  font-family: Menlo, "Courier New", monospace;
  font-size: 12px;
  opacity: 0.85;
}
.org-hr {
  border: 0;
  border-top: 1px solid #d1d5db;
  margin: 8px 0;
}
.org-link {
  color: #1a73e8;
  text-decoration: underline;
}
.org-internal-link {
  color: #0f766e;
  background: #f0fdfa;
  border: 1px solid #99f6e4;
  border-radius: 3px;
  padding: 0 4px;
}
.org-inline-code, .org-verbatim {
  font-family: Menlo, "Courier New", monospace;
  font-size: 12.5px;
  background: #f3f4f6;
  border: 1px solid #e5e7eb;
  border-radius: 3px;
  padding: 0 3px;
  color: #111827;
}
.org-ts {
  font-family: Menlo, "Courier New", monospace;
  font-size: 11.5px;
  border-radius: 3px;
  padding: 0 4px;
}
.org-ts-active { color: #1d4ed8; background: #eff6ff; }
.org-ts-inactive { color: #4b5563; background: #f3f4f6; }
.org-cookie {
  font-family: Menlo, "Courier New", monospace;
  font-size: 11px;
  font-weight: 700;
  color: #b45309;
  background: #fef3c7;
  border-radius: 3px;
  padding: 0 4px;
}
.org-cookie-done {
  color: #15803d;
  background: #dcfce7;
}
.org-drawer {
  margin: 5px 0;
  border: 1px solid #e5e7eb;
  border-radius: 5px;
  background: #f8fafc;
}
.org-drawer-title {
  cursor: pointer;
  padding: 3px 8px;
  font-family: Menlo, "Courier New", monospace;
  font-size: 11px;
  color: #475569;
  font-weight: 600;
}
.org-drawer-body {
  border-top: 1px solid #e5e7eb;
  padding: 5px 8px;
  font-size: 12px;
}
.org-drawer-lines {
  font-family: Menlo, "Courier New", monospace;
  font-size: 11.5px;
  color: #374151;
}
.org-props {
  width: 100%;
  border-collapse: collapse;
  font-size: 11.5px;
}
.org-props th {
  text-align: left;
  color: #475569;
  font-family: Menlo, "Courier New", monospace;
  padding: 2px 8px 2px 0;
  vertical-align: top;
}
.org-props td {
  color: #111827;
  padding: 2px 0;
}
.org-code-card {
  margin: 6px 0;
  border: 1px solid #d1d5db;
  border-radius: 5px;
  overflow: hidden;
  background: #f9fafb;
}
.org-code-lang {
  background: #e5e7eb;
  color: #374151;
  font-family: Menlo, "Courier New", monospace;
  font-size: 10.5px;
  font-weight: 700;
  padding: 2px 8px;
}
.org-code {
  margin: 0;
  padding: 8px;
  font-family: Menlo, "Courier New", monospace;
  font-size: 12px;
  line-height: 1.45;
  overflow-x: auto;
  -webkit-overflow-scrolling: touch;
}
.org-quote {
  margin: 6px 0;
  padding: 5px 10px;
  border-left: 3px solid #9ca3af;
  background: #f9fafb;
  color: #374151;
  font-style: italic;
}
.org-verse {
  margin: 6px 0;
  padding: 6px 10px;
  background: #f9fafb;
  font-family: Georgia, serif;
}
.org-center {
  text-align: center;
  margin: 6px 0;
}
.org-callout {
  margin: 6px 0;
  padding: 6px 10px;
  border: 1px solid #bfdbfe;
  border-left: 3px solid #2563eb;
  border-radius: 4px;
  background: #eff6ff;
}
.org-callout-title {
  font-size: 11px;
  font-weight: 700;
  color: #1d4ed8;
  margin-bottom: 2px;
}
.org-table-wrap {
  margin: 6px 0;
  overflow-x: auto;
  -webkit-overflow-scrolling: touch;
}
.org-table {
  border-collapse: collapse;
  font-size: 12.5px;
  min-width: 100%;
}
.org-table th, .org-table td {
  border: 1px solid #d1d5db;
  padding: 4px 8px;
  text-align: left;
  vertical-align: top;
}
.org-table th {
  background: #f3f4f6;
  font-weight: 700;
}
.org-table td.num {
  text-align: right;
  font-variant-numeric: tabular-nums;
}
.org-list {
  margin: 3px 0 4px 0;
  padding-left: 20px;
}
.org-list li {
  margin: 2px 0;
}
.org-li-cb {
  list-style: none;
  margin-left: -14px;
}
.org-cb {
  font-size: 14px;
  margin-right: 3px;
}
.org-cb-done { color: #15803d; }
.org-cb-partial { color: #b45309; }
.org-item-done {
  color: #6b7280;
  text-decoration: line-through;
}
.org-desc-term {
  font-weight: 700;
  color: #111827;
}
mark.org-hit {
  background: #fef08a;
  color: #111827;
  border-radius: 2px;
  padding: 0 1px;
}
mark.org-hit-active {
  background: #fb923c;
  color: #111827;
  outline: 2px solid #ea580c;
}
.org-hit-active-node > .org-summary,
.org-hit-active-node > .org-summary-main {
  background: #ffedd5;
  outline: 2px solid #ea580c;
  border-radius: 4px;
}
.org-empty {
  color: #6b7280;
  font-style: italic;
  padding: 18px 8px;
  text-align: center;
}
"""

_SCROLL_JS = """
document.addEventListener('DOMContentLoaded', function() {
  var el = document.querySelector('.org-hit-active, .org-hit-active-node');
  if (el && el.scrollIntoView) {
    try {
      el.scrollIntoView({block: 'center'});
    } catch (e) {
      el.scrollIntoView(true);
    }
  }
});
"""


def render_org_html(
    doc: OrgDocument,
    *,
    filename: str = "",
    word_wrap: bool = True,
    search_query: str = "",
    active_match_index: int = 0,
    filter_headings: bool = False,
    fold_all: bool = False,
    today: date | None = None,
) -> OrgSearchResult:
    """Render an OrgDocument to self-contained HTML with formatting, search, and wrap mode."""
    current_day = today or date.today()
    parsed = _parse_search_query(search_query)
    highlight_re = _build_highlight_re(parsed.highlight_terms)
    has_highlight_terms = highlight_re is not None

    # Header block (#+TITLE / metadata / filetags)
    header_parts: list[str] = []
    title_text = doc.title or filename
    if title_text:
        header_parts.append(f'<h1 class="org-doc-title">{_highlight_text_node(title_text, highlight_re)}</h1>')
    meta_chips: list[str] = []
    for key in ("AUTHOR", "DATE", "EMAIL", "DESCRIPTION"):
        val = doc.metadata.get(key)
        if val:
            meta_chips.append(
                f'<span class="org-meta-chip">{key}: {_highlight_text_node(val, highlight_re)}</span>'
            )
    if doc.filetags:
        ft = ":" + ":".join(doc.filetags) + ":"
        meta_chips.append(f'<span class="org-meta-chip">TAGS: {_highlight_text_node(ft, highlight_re)}</span>')
    if meta_chips:
        header_parts.append(f'<div class="org-doc-meta">{"".join(meta_chips)}</div>')
    doc_header_html = f'<header class="org-doc-header">{"".join(header_parts)}</header>' if header_parts else ""

    preamble_html = ""
    if doc.preamble:
        rendered_preamble = _render_body_blocks(doc.preamble, highlight_re)
        if not (filter_headings and parsed.has_query):
            preamble_html = f'<section class="org-preamble">{rendered_preamble}</section>'
        elif has_highlight_terms and '<mark class="org-hit">' in rendered_preamble:
            preamble_html = f'<section class="org-preamble">{rendered_preamble}</section>'

    total_headings = len(doc.headings)
    matched_headings = 0

    if not doc.headings and not doc.preamble and doc.raw_text:
        body_html = _render_body_blocks(doc.raw_text, highlight_re)
    elif filter_headings and parsed.has_query:
        cards: list[str] = []
        for heading in doc.headings:
            head_html = _render_heading_header(heading, current_day, highlight_re, show_breadcrumb=True)
            h_body_html = _render_body_blocks(heading.body, highlight_re)
            matched = _heading_matches(heading, parsed, current_day)
            if has_highlight_terms and (
                '<mark class="org-hit">' in head_html or '<mark class="org-hit">' in h_body_html
            ):
                matched = True
            if not matched:
                continue
            matched_headings += 1
            lvl = min(max(heading.level, 1), 6)
            classes = ["org-node", f"level-{lvl}", "org-node-matched"]
            if "ARCHIVE" in heading.all_tags:
                classes.append("org-archived")
            node_attr = ' data-match-node="1"' if not has_highlight_terms else ""
            if h_body_html:
                cards.append(
                    f'<details class="{" ".join(classes)}"{node_attr} open>'
                    f'<summary class="org-summary">{head_html}</summary>'
                    f'<div class="org-body">{h_body_html}</div></details>'
                )
            else:
                cards.append(
                    f'<div class="{" ".join(classes)} org-leaf"{node_attr}>'
                    f'<div class="org-summary org-leaf-head">{head_html}</div></div>'
                )
        if cards:
            body_html = "".join(cards)
        elif not preamble_html:
            esc_query = html.escape(search_query.strip(), quote=False)
            body_html = f'<div class="org-empty">No headings match &ldquo;{esc_query}&rdquo;.</div>'
        else:
            body_html = ""
    else:
        roots = _build_outline_tree(doc.headings)
        for root in roots:
            matched_headings += _annotate_matches(root, parsed, current_day, highlight_re)
        body_html = "".join(
            _render_tree_node(
                root,
                fold_all=fold_all,
                has_query=parsed.has_query,
                mark_match_nodes=parsed.has_query and not has_highlight_terms,
            )
            for root in roots
        )

    content_html = f"{doc_header_html}{preamble_html}{body_html}"
    if parsed.has_query:
        content_html, match_count, active_idx = _apply_active_marks(
            content_html,
            active_match_index=active_match_index,
            has_highlight_terms=has_highlight_terms,
        )
    else:
        match_count = 0
        active_idx = 0

    wrap_cls = "wrap-on" if word_wrap else "wrap-off"
    page_title = html.escape(title_text or "Org Document", quote=False)
    full_html = (
        "<!DOCTYPE html>"
        '<html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1, maximum-scale=3, user-scalable=yes">'
        f"<title>{page_title}</title>"
        f"<style>{_VIEWPORT_CSS}</style>"
        "</head>"
        f'<body class="{wrap_cls}"><div id="org-root">{content_html}</div>'
        f"<script>{_SCROLL_JS}</script>"
        "</body></html>"
    )

    return OrgSearchResult(
        html=full_html,
        match_count=match_count,
        matched_headings=matched_headings,
        total_headings=total_headings,
        active_match_index=active_idx,
        has_query=parsed.has_query,
    )
