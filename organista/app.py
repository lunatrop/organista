"""Pythonista iOS UI for browsing and reading Org-mode files."""

from __future__ import annotations

import ui  # type: ignore[import-not-found]

from organista.org_parser import OrgDocument, parse_org
from organista.sources import GoogleDriveSource, ICloudDriveSource, OrgFileEntry, OrgSource


def format_document_summary(doc: OrgDocument) -> str:
    """Format parsed OrgDocument headings and metadata for display."""
    lines: list[str] = []
    if doc.title:
        lines.append(f"# {doc.title}")
        lines.append("")
    if doc.preamble:
        lines.append(doc.preamble)
        lines.append("")
    for heading in doc.headings:
        indent = "  " * max(0, heading.level - 1)
        todo = f"[{heading.todo}] " if heading.todo else ""
        prio = f"(#{heading.priority}) " if heading.priority else ""
        tags = f"  :{':'.join(heading.tags)}:" if heading.tags else ""
        lines.append(f"{indent}{'*' * heading.level} {todo}{prio}{heading.title}{tags}")
        if heading.scheduled or heading.deadline:
            sched = f"SCHEDULED: {heading.scheduled} " if heading.scheduled else ""
            dead = f"DEADLINE: {heading.deadline}" if heading.deadline else ""
            lines.append(f"{indent}  {sched}{dead}".rstrip())
        if heading.body:
            for body_line in heading.body.splitlines():
                lines.append(f"{indent}  {body_line}")
    return "\n".join(lines) if lines else doc.raw_text


class OrganistaView(ui.View):
    """Main Pythonista view for Organista."""

    def __init__(
        self,
        icloud_source: OrgSource | None = None,
        gdrive_source: OrgSource | None = None,
    ) -> None:
        super().__init__()
        self.name = "Organista"
        self.background_color = "#ffffff"
        self.sources: list[OrgSource] = [
            icloud_source or ICloudDriveSource(),
            gdrive_source or GoogleDriveSource(),
        ]
        self.current_source_index = 0
        self.entries: list[OrgFileEntry] = []

        self.segmented = ui.SegmentedControl(
            segments=[s.name for s in self.sources],
            selected_index=0,
            action=self._on_source_change,
        )
        self.segmented.frame = (12, 10, 350, 32)
        self.segmented.flex = "W"
        self.add_subview(self.segmented)

        self.status_label = ui.Label(frame=(12, 48, 350, 22))
        self.status_label.font = ("<system>", 12)
        self.status_label.text_color = "#666666"
        self.status_label.flex = "W"
        self.add_subview(self.status_label)

        self.table = ui.TableView(frame=(0, 76, 375, 240))
        self.table.flex = "W"
        self.table.data_source = self
        self.table.delegate = self
        self.add_subview(self.table)

        self.detail_text = ui.TextView(frame=(0, 322, 375, 280))
        self.detail_text.flex = "WH"
        self.detail_text.editable = False
        self.detail_text.font = ("Menlo", 13)
        self.detail_text.background_color = "#f8f9fa"
        self.add_subview(self.detail_text)

        self.refresh_files()

    @property
    def active_source(self) -> OrgSource:
        return self.sources[self.current_source_index]

    def _on_source_change(self, sender: ui.SegmentedControl) -> None:
        self.current_source_index = sender.selected_index
        self.refresh_files()

    def refresh_files(self) -> None:
        source = self.active_source
        try:
            self.entries = source.list_org_files()
            self.status_label.text = f"{source.name}: {len(self.entries)} .org file(s)"
            self.detail_text.text = ""
        except Exception as exc:
            self.entries = []
            self.status_label.text = f"{source.name}: error"
            self.detail_text.text = str(exc)
        self.table.reload_data()

    def tableview_number_of_rows(self, tableview: ui.TableView, section: int) -> int:
        return len(self.entries)

    def tableview_cell_for_row(
        self, tableview: ui.TableView, section: int, row: int
    ) -> ui.TableViewCell:
        cell = ui.TableViewCell("subtitle")
        entry = self.entries[row]
        cell.text_label.text = entry.name
        cell.detail_text_label.text = entry.modified_time or entry.source
        return cell

    def tableview_did_select(self, tableview: ui.TableView, section: int, row: int) -> None:
        entry = self.entries[row]
        try:
            raw = self.active_source.read_org_file(entry.identifier)
            doc = parse_org(raw)
            self.detail_text.text = format_document_summary(doc)
        except Exception as exc:
            self.detail_text.text = f"Failed to read {entry.name}:\n{exc}"


def launch() -> OrganistaView:
    """Create and present the Organista UI."""
    view = OrganistaView()
    view.present("sheet")
    return view
