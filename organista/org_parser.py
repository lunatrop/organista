"""Pure-Python Org-mode parser using only the standard library."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

_META_RE = re.compile(r"^#\+(\w+):\s*(.*)$")
_HEADING_RE = re.compile(r"^(\*+)[ \t]+(.*)$")
_PRIORITY_RE = re.compile(r"^\[#([A-Z])\][ \t]+(.*)$")
_TAGS_RE = re.compile(r"^(.*?)(?:[ \t]+|^):([\w@#%:]+):[ \t]*$")
_PLANNING_RE = re.compile(r"\b(SCHEDULED|DEADLINE|CLOSED):\s*([<\[][^>\]]+[>\]])")
_BEGIN_LITERAL_RE = re.compile(r"^[ \t]*#\+BEGIN_(SRC|EXAMPLE|EXPORT|LATEX)\b", re.IGNORECASE)
_END_LITERAL_RE = re.compile(r"^[ \t]*#\+END_(SRC|EXAMPLE|EXPORT|LATEX)\b", re.IGNORECASE)
_PROPS_START_RE = re.compile(r"^[ \t]*:PROPERTIES:[ \t]*$", re.IGNORECASE)
_DRAWER_END_RE = re.compile(r"^[ \t]*:END:[ \t]*$", re.IGNORECASE)
_PROP_ENTRY_RE = re.compile(r"^[ \t]*:([A-Za-z0-9_+-]+):[ \t]*(.*?)[ \t]*$")
_KW_SUFFIX_RE = re.compile(r"\([^)]*\)$")
_AFFILIATED_KEYWORDS: frozenset[str] = frozenset(
    {
        "ATTR_LATEX",
        "ATTR_HTML",
        "ATTR_ORG",
        "ATTR_ASCII",
        "ATTR_BEAMER",
        "ATTR_ODT",
        "CAPTION",
        "NAME",
        "LABEL",
        "TBLNAME",
        "RESULTS",
        "HEADER",
        "LATEX",
    }
)

DEFAULT_ACTIVE_KEYWORDS: tuple[str, ...] = ("TODO", "NEXT", "WAITING", "HOLD")
DEFAULT_DONE_KEYWORDS: tuple[str, ...] = ("DONE", "CANCELED", "CANCELLED")
DEFAULT_TODO_KEYWORDS: tuple[str, ...] = DEFAULT_ACTIVE_KEYWORDS + DEFAULT_DONE_KEYWORDS


def _dedupe(items: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for item in items:
        if item and item not in seen:
            seen.add(item)
            result.append(item)
    return result


@dataclass
class OrgHeading:
    """Represents a single Org-mode heading and its body."""

    level: int
    title: str
    todo: str | None = None
    priority: str | None = None
    tags: list[str] = field(default_factory=list)
    scheduled: str | None = None
    deadline: str | None = None
    body: str = ""
    line_number: int = 1
    closed: str | None = None
    is_done_state: bool = False
    inherited_tags: list[str] = field(default_factory=list)
    properties: dict[str, str] = field(default_factory=dict)
    ancestors: list[str] = field(default_factory=list)

    @property
    def all_tags(self) -> list[str]:
        """Return deduplicated inherited and own tags preserving order."""
        return _dedupe([*self.inherited_tags, *self.tags])


@dataclass
class OrgDocument:
    """Represents a parsed Org-mode file."""

    metadata: dict[str, str] = field(default_factory=dict)
    preamble: str = ""
    headings: list[OrgHeading] = field(default_factory=list)
    raw_text: str = ""
    todo_keywords: tuple[str, ...] = DEFAULT_ACTIVE_KEYWORDS
    done_keywords: tuple[str, ...] = DEFAULT_DONE_KEYWORDS
    filetags: list[str] = field(default_factory=list)

    @property
    def title(self) -> str | None:
        return self.metadata.get("TITLE")

    def todos(self, include_done: bool = False) -> list[OrgHeading]:
        """Return headings that have a TODO keyword."""
        done_words = set(self.done_keywords)
        result: list[OrgHeading] = []
        for heading in self.headings:
            if not heading.todo:
                continue
            if not include_done and (heading.is_done_state or heading.todo in done_words):
                continue
            result.append(heading)
        return result

    def by_tag(self, tag: str, include_inherited: bool = False) -> list[OrgHeading]:
        """Return headings matching a given tag."""
        if include_inherited:
            return [h for h in self.headings if tag in h.all_tags]
        return [h for h in self.headings if tag in h.tags]


def _parse_todo_line(raw_todo: str) -> tuple[list[str], list[str]]:
    """Parse one #+TODO / #+SEQ_TODO / #+TYP_TODO line into (active, done)."""
    tokens = [tok for tok in raw_todo.split() if tok]
    if not tokens:
        return [], []

    cleaned: list[str] = []
    for tok in tokens:
        if tok == "|":
            cleaned.append("|")
        else:
            word = _KW_SUFFIX_RE.sub("", tok).strip()
            if word:
                cleaned.append(word)

    if "|" in cleaned:
        sep = cleaned.index("|")
        active = [w for w in cleaned[:sep] if w != "|"]
        done = [w for w in cleaned[sep + 1 :] if w != "|"]
    elif len(cleaned) == 1:
        active = []
        done = cleaned
    else:
        active = cleaned[:-1]
        done = [cleaned[-1]]
    return active, done


def _parse_filetags_line(raw_tags: str) -> list[str]:
    """Parse a #+FILETAGS value (colon-delimited or whitespace-separated)."""
    result: list[str] = []
    for token in raw_tags.split():
        for part in token.split(":"):
            cleaned = part.strip()
            if cleaned:
                result.append(cleaned)
    return result


def parse_org(text: str) -> OrgDocument:
    """Parse Org-mode text into an OrgDocument."""
    lines = text.splitlines()
    metadata: dict[str, str] = {}
    preamble_lines: list[str] = []
    headings: list[OrgHeading] = []

    active_kw_list: list[str] = []
    done_kw_list: list[str] = []
    has_custom_todos = False
    filetags: list[str] = []

    current_heading: OrgHeading | None = None
    current_body: list[str] = []
    in_literal_block: str | None = None
    in_properties_drawer = False
    ancestor_stack: list[tuple[int, str, list[str]]] = []

    def _current_todo_sets() -> tuple[set[str], set[str]]:
        if has_custom_todos:
            return set(active_kw_list), set(done_kw_list)
        return set(DEFAULT_ACTIVE_KEYWORDS), set(DEFAULT_DONE_KEYWORDS)

    def _flush_heading() -> None:
        nonlocal current_heading, current_body, in_properties_drawer
        if current_heading is not None:
            current_heading.body = "\n".join(current_body).strip("\n")
            headings.append(current_heading)
            current_heading = None
            current_body = []
        in_properties_drawer = False

    for idx, line in enumerate(lines, start=1):
        if in_literal_block is not None:
            end_match = _END_LITERAL_RE.match(line)
            if end_match and end_match.group(1).upper() == in_literal_block:
                in_literal_block = None
            if current_heading is None:
                preamble_lines.append(line)
            else:
                current_body.append(line)
            continue

        begin_match = _BEGIN_LITERAL_RE.match(line)
        if begin_match:
            in_literal_block = begin_match.group(1).upper()
            in_properties_drawer = False
            if current_heading is None:
                preamble_lines.append(line)
            else:
                current_body.append(line)
            continue

        heading_match = _HEADING_RE.match(line)
        if heading_match:
            _flush_heading()
            stars, rest = heading_match.groups()
            level = len(stars)

            tags: list[str] = []
            tags_match = _TAGS_RE.match(rest)
            if tags_match:
                rest, raw_tags = tags_match.groups()
                tags = [t for t in raw_tags.split(":") if t]

            active_kws, done_kws = _current_todo_sets()
            all_todo_kws = active_kws | done_kws

            todo: str | None = None
            parts = rest.split(None, 1)
            if parts and parts[0] in all_todo_kws:
                todo = parts[0]
                rest = parts[1] if len(parts) > 1 else ""

            priority: str | None = None
            prio_match = _PRIORITY_RE.match(rest)
            if prio_match:
                priority, rest = prio_match.groups()

            title = rest.strip()
            while ancestor_stack and ancestor_stack[-1][0] >= level:
                ancestor_stack.pop()
            ancestors = [anc_title for _, anc_title, _ in ancestor_stack]
            parent_tags = ancestor_stack[-1][2] if ancestor_stack else []
            inherited_tags = _dedupe([*filetags, *parent_tags])
            cumulative_tags = _dedupe([*inherited_tags, *tags])
            ancestor_stack.append((level, title, cumulative_tags))

            current_heading = OrgHeading(
                level=level,
                title=title,
                todo=todo,
                priority=priority,
                tags=tags,
                line_number=idx,
                is_done_state=bool(todo and todo in done_kws),
                inherited_tags=inherited_tags,
                ancestors=ancestors,
            )
            continue

        if current_heading is None:
            meta_match = _META_RE.match(line)
            if meta_match:
                key, value = meta_match.groups()
                upper_key = key.upper()
                if upper_key in _AFFILIATED_KEYWORDS or upper_key.startswith("ATTR_"):
                    preamble_lines.append(line)
                    continue
                metadata[upper_key] = value.strip()
                if upper_key in ("TODO", "SEQ_TODO", "TYP_TODO"):
                    active_part, done_part = _parse_todo_line(value)
                    if active_part or done_part:
                        has_custom_todos = True
                        active_kw_list = _dedupe([*active_kw_list, *active_part])
                        done_kw_list = _dedupe([*done_kw_list, *done_part])
                elif upper_key == "FILETAGS":
                    filetags = _dedupe([*filetags, *_parse_filetags_line(value)])
            else:
                preamble_lines.append(line)
        else:
            if in_properties_drawer:
                if _DRAWER_END_RE.match(line):
                    in_properties_drawer = False
                else:
                    prop_match = _PROP_ENTRY_RE.match(line)
                    if prop_match:
                        prop_key, prop_val = prop_match.groups()
                        current_heading.properties[prop_key.upper()] = prop_val
                current_body.append(line)
                continue

            if _PROPS_START_RE.match(line):
                in_properties_drawer = True
                current_body.append(line)
                continue

            planning_matches = _PLANNING_RE.findall(line)
            if planning_matches and line.lstrip().startswith(("SCHEDULED:", "DEADLINE:", "CLOSED:")):
                for kind, timestamp in planning_matches:
                    if kind == "SCHEDULED":
                        current_heading.scheduled = timestamp
                    elif kind == "DEADLINE":
                        current_heading.deadline = timestamp
                    elif kind == "CLOSED":
                        current_heading.closed = timestamp
            else:
                current_body.append(line)

    _flush_heading()

    final_active = tuple(active_kw_list) if has_custom_todos else DEFAULT_ACTIVE_KEYWORDS
    final_done = tuple(done_kw_list) if has_custom_todos else DEFAULT_DONE_KEYWORDS

    return OrgDocument(
        metadata=metadata,
        preamble="\n".join(preamble_lines).strip("\n"),
        headings=headings,
        raw_text=text,
        todo_keywords=final_active,
        done_keywords=final_done,
        filetags=filetags,
    )
