"""Pure-Python Org-mode parser using only the standard library."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

_META_RE = re.compile(r"^#\+(\w+):\s*(.*)$")
_HEADING_RE = re.compile(r"^(\*+)\s+(.*)$")
_PRIORITY_RE = re.compile(r"^\[#([A-Z])\]\s+(.*)$")
_TAGS_RE = re.compile(r"^(.*?)\s+:([\w@#%:]+):\s*$")
_PLANNING_RE = re.compile(r"\b(SCHEDULED|DEADLINE|CLOSED):\s*([<\[][^>\]]+[>\]])")

DEFAULT_TODO_KEYWORDS = ("TODO", "NEXT", "WAITING", "HOLD", "DONE", "CANCELED", "CANCELLED")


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


@dataclass
class OrgDocument:
    """Represents a parsed Org-mode file."""

    metadata: dict[str, str] = field(default_factory=dict)
    preamble: str = ""
    headings: list[OrgHeading] = field(default_factory=list)
    raw_text: str = ""

    @property
    def title(self) -> str | None:
        return self.metadata.get("TITLE")

    def todos(self, include_done: bool = False) -> list[OrgHeading]:
        """Return headings that have a TODO keyword."""
        done_words = {"DONE", "CANCELED", "CANCELLED"}
        result: list[OrgHeading] = []
        for heading in self.headings:
            if not heading.todo:
                continue
            if not include_done and heading.todo in done_words:
                continue
            result.append(heading)
        return result

    def by_tag(self, tag: str) -> list[OrgHeading]:
        """Return headings matching a given tag."""
        return [h for h in self.headings if tag in h.tags]


def _parse_todo_keywords(metadata: dict[str, str]) -> set[str]:
    raw_todo = metadata.get("TODO")
    if not raw_todo:
        return set(DEFAULT_TODO_KEYWORDS)
    words = {token.strip("()") for token in raw_todo.split() if token not in {"|", ""}}
    return words or set(DEFAULT_TODO_KEYWORDS)


def parse_org(text: str) -> OrgDocument:
    """Parse Org-mode text into an OrgDocument."""
    lines = text.splitlines()
    metadata: dict[str, str] = {}
    preamble_lines: list[str] = []
    headings: list[OrgHeading] = []

    current_heading: OrgHeading | None = None
    current_body: list[str] = []
    todo_keywords = set(DEFAULT_TODO_KEYWORDS)

    def _flush_heading() -> None:
        nonlocal current_heading, current_body
        if current_heading is not None:
            current_heading.body = "\n".join(current_body).strip("\n")
            headings.append(current_heading)
            current_heading = None
            current_body = []

    for idx, line in enumerate(lines, start=1):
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

            todo: str | None = None
            parts = rest.split(None, 1)
            if parts and parts[0] in todo_keywords:
                todo = parts[0]
                rest = parts[1] if len(parts) > 1 else ""

            priority: str | None = None
            prio_match = _PRIORITY_RE.match(rest)
            if prio_match:
                priority, rest = prio_match.groups()

            current_heading = OrgHeading(
                level=level,
                title=rest.strip(),
                todo=todo,
                priority=priority,
                tags=tags,
                line_number=idx,
            )
            continue

        if current_heading is None:
            meta_match = _META_RE.match(line)
            if meta_match:
                key, value = meta_match.groups()
                upper_key = key.upper()
                metadata[upper_key] = value.strip()
                if upper_key == "TODO":
                    todo_keywords = _parse_todo_keywords(metadata)
            else:
                preamble_lines.append(line)
        else:
            planning_matches = _PLANNING_RE.findall(line)
            if planning_matches and line.lstrip().startswith(("SCHEDULED:", "DEADLINE:", "CLOSED:")):
                for kind, timestamp in planning_matches:
                    if kind == "SCHEDULED":
                        current_heading.scheduled = timestamp
                    elif kind == "DEADLINE":
                        current_heading.deadline = timestamp
            else:
                current_body.append(line)

    _flush_heading()

    return OrgDocument(
        metadata=metadata,
        preamble="\n".join(preamble_lines).strip("\n"),
        headings=headings,
        raw_text=text,
    )
