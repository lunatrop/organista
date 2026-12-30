"""Pythonista iOS UI for browsing and reading Org-mode files from Google Drive."""

from __future__ import annotations

import secrets
import webbrowser
from pathlib import Path
from typing import Callable

import ui  # type: ignore[import-not-found]

from organista.gdrive_auth import (
    GoogleAuthRequiredError,
    OAuthClientConfig,
    OAuthTokenSet,
    build_authorization_url,
    exchange_code_for_tokens,
    extract_code_from_callback_url,
    generate_pkce_pair,
    run_loopback_oauth_flow,
)
from organista.org_format import ViewportPrefsStore
from organista.org_parser import OrgDocument, parse_org
from organista.sources import (
    DriveRootFolder,
    DriveRootStore,
    GoogleDriveSource,
    ICloudDriveSource,
    OrgFileEntry,
    OrgSource,
    PickedOrgFilesStore,
)
from organista.viewport import OrgViewportView

try:
    import dialogs  # type: ignore[import-not-found]
except ImportError:  # pragma: no cover
    dialogs = None

NAV_UP_ID = "__nav_up__"
CLEAR_ROOTS_ID = "__clear_roots__"

GOOGLE_DRIVE_SETUP_GUIDE = """Google Drive Setup Guide
========================

Option 1 — Instant (No OAuth Setup)
  1. Tap 'Pick File' above.
  2. Choose Google Drive in the iOS Files picker.
  3. Select any .org file to import and read it immediately.
     (Imported files are cached locally for quick access.)

Option 2 — Full Google Drive Sync (OAuth 2.0)
  1. In Google Cloud Console, enable the Google Drive API.
  2. Configure the OAuth consent screen (External, Testing)
     and add your Google account under Test users.
  3. Create Credentials -> OAuth client ID -> Desktop app.
  4. Download credentials.json to your iPhone (Files / Drive).
  5. Tap 'Google Sign-In' above -> 'Import credentials.json from Files'.
  6. Complete sign-in in the in-app Safari window.
  7. Tap 'Roots' to pick one or more Google Drive root folders.

Notes:
  • iCloud Drive is temporarily disabled.
  • Tokens are stored securely in Pythonista's keychain.
"""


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


def _make_toolbar_button(
    title: str,
    action: object,
    font_size: int = 12,
    primary: bool = False,
) -> ui.Button:
    btn = ui.Button(title=title, action=action)
    btn.corner_radius = 6
    if primary:
        btn.background_color = "#1a73e8"
        btn.tint_color = "#ffffff"
    else:
        btn.background_color = "#eef3fc"
        btn.tint_color = "#1a73e8"
    btn.font = ("<system-bold>", font_size)
    return btn


class DriveFolderPickerView(ui.View):
    """Overlay folder browser to select one or more Google Drive root directories."""

    def __init__(
        self,
        gdrive_source: GoogleDriveSource,
        root_store: DriveRootStore,
        on_done: Callable[[], None],
    ) -> None:
        super().__init__()
        self.name = "Root Directories"
        self.background_color = "#ffffff"
        self.frame = (0, 0, 375, 667)

        self.gdrive_source = gdrive_source
        self.root_store = root_store
        self.on_done = on_done

        self.folder_stack: list[tuple[str, str]] = [
            (GoogleDriveSource.MY_DRIVE_ROOT_ID, "My Drive")
        ]
        self.subfolders: list[OrgFileEntry] = []
        self.preview_files: list[OrgFileEntry] = []
        self.selected_roots: list[DriveRootFolder] = self.root_store.load_roots()

        self.only_button = _make_toolbar_button(
            "Use This Folder",
            self._on_only_tapped,
            primary=True,
        )
        self.add_button = _make_toolbar_button("+ Add Root", self._on_add_tapped)
        self.done_button = _make_toolbar_button("Done", self._on_done_tapped)
        self.add_subview(self.only_button)
        self.add_subview(self.add_button)
        self.add_subview(self.done_button)

        self.path_label = ui.Label(frame=(12, 50, 351, 22))
        self.path_label.font = ("<system>", 12)
        self.path_label.text_color = "#666666"
        self.path_label.flex = "W"
        self.add_subview(self.path_label)

        self.table = ui.TableView(frame=(0, 76, 375, 591))
        self.table.flex = "WH"
        self.table.data_source = self
        self.table.delegate = self
        self.add_subview(self.table)

        self.layout()
        self._update_action_buttons()

    def layout(self) -> None:
        """Resize picker toolbar buttons, path label, and folder table."""
        width = max(self.width, 320)
        height = max(self.height, 400)
        pad = 12
        gap = 8
        avail = width - (pad * 2) - (gap * 2)

        only_w = int(avail * 0.42)
        add_w = int(avail * 0.36)
        done_w = avail - only_w - add_w

        self.only_button.frame = (pad, 10, only_w, 34)
        self.add_button.frame = (pad + only_w + gap, 10, add_w, 34)
        self.done_button.frame = (pad + only_w + gap + add_w + gap, 10, done_w, 34)

        self.path_label.frame = (pad, 50, width - (pad * 2), 22)
        self.table.frame = (0, 76, width, max(height - 76, 120))

    def current_drive_root_folder(self) -> DriveRootFolder | None:
        """Return the currently browsed folder as a DriveRootFolder, or None if virtual."""
        cur_id, cur_name = self.folder_stack[-1]
        if cur_id == GoogleDriveSource.SHARED_WITH_ME_ID:
            return None
        path = " / ".join(name for _, name in self.folder_stack)
        return DriveRootFolder(folder_id=cur_id, name=cur_name, path=path)

    def _update_action_buttons(self) -> None:
        current = self.current_drive_root_folder()
        if current is None:
            self.add_button.enabled = False
            self.add_button.hidden = True
            self.only_button.enabled = False
            self.only_button.hidden = True
            return

        self.add_button.enabled = True
        self.add_button.hidden = False
        self.only_button.enabled = True
        self.only_button.hidden = False

        selected_ids = {root.folder_id for root in self.selected_roots}
        if current.folder_id in selected_ids:
            self.add_button.title = "✓ Root Added"
        else:
            self.add_button.title = "+ Add Root"

    def _breadcrumb_text(self) -> str:
        return "Browsing: " + " / ".join(name for _, name in self.folder_stack)

    def refresh_subfolders(self) -> None:
        """Fetch subfolders and preview .org files for the current folder stack top."""
        self.selected_roots = self.root_store.load_roots()
        cur_id, _ = self.folder_stack[-1]
        self.path_label.text = f"Loading {self._breadcrumb_text()}..."
        self._update_action_buttons()
        try:
            items = self.gdrive_source.list_directory_contents(cur_id)
            self.subfolders = [entry for entry in items if entry.is_folder]
            self.preview_files = [entry for entry in items if not entry.is_folder]
            self.path_label.text = (
                f"{self._breadcrumb_text()} "
                f"({len(self.subfolders)} folder(s), {len(self.preview_files)} .org)"
            )
        except Exception as exc:
            self.subfolders = []
            self.preview_files = []
            self.path_label.text = f"Error loading folder: {exc}"
        self.table.reload_data()

    def _section0_rows(self) -> list[OrgFileEntry]:
        rows: list[OrgFileEntry] = []
        if len(self.folder_stack) > 1:
            parent_name = self.folder_stack[-2][1]
            rows.append(
                OrgFileEntry(
                    name=f".. (Up to {parent_name})",
                    identifier=NAV_UP_ID,
                    source="Navigation",
                    is_folder=True,
                )
            )
        rows.extend(self.subfolders)
        if len(self.folder_stack) == 1:
            rows.append(
                OrgFileEntry(
                    name="Shared with me",
                    identifier=GoogleDriveSource.SHARED_WITH_ME_ID,
                    source=self.gdrive_source.name,
                    modified_time="Folders shared with your account",
                    is_folder=True,
                )
            )
        rows.extend(self.preview_files)
        return rows

    def _finish(self) -> None:
        self.on_done()

    @ui.in_background
    def _on_add_tapped(self, sender: object) -> None:
        current = self.current_drive_root_folder()
        if current is None:
            return
        selected_ids = {root.folder_id for root in self.selected_roots}
        if current.folder_id in selected_ids:
            self.selected_roots = self.root_store.remove_root(current.folder_id)
        else:
            self.selected_roots = self.root_store.add_root(current)
        self._update_action_buttons()
        self.table.reload_data()

    @ui.in_background
    def _on_only_tapped(self, sender: object) -> None:
        current = self.current_drive_root_folder()
        if current is None:
            return
        self.selected_roots = self.root_store.set_single_root(current)
        self._finish()

    @ui.in_background
    def _on_done_tapped(self, sender: object) -> None:
        self._finish()

    def tableview_number_of_sections(self, tableview: ui.TableView) -> int:
        return 2

    def tableview_title_for_header(self, tableview: ui.TableView, section: int) -> str:
        if section == 0:
            return "Browse Google Drive Folders"
        return f"Selected Root Directories ({len(self.selected_roots)})"

    def tableview_number_of_rows(self, tableview: ui.TableView, section: int) -> int:
        if section == 0:
            return len(self._section0_rows())
        return len(self.selected_roots) + 1 if self.selected_roots else 1

    def tableview_cell_for_row(
        self, tableview: ui.TableView, section: int, row: int
    ) -> ui.TableViewCell:
        cell = ui.TableViewCell("subtitle")
        if section == 0:
            entry = self._section0_rows()[row]
            if entry.identifier == NAV_UP_ID:
                cell.text_label.text = f"⬅️ {entry.name}"
                cell.detail_text_label.text = "Parent directory"
            elif entry.identifier == GoogleDriveSource.SHARED_WITH_ME_ID:
                cell.text_label.text = f"👥 {entry.name}/"
                cell.detail_text_label.text = entry.modified_time or "Shared folders"
                cell.accessory_type = "disclosure_indicator"
            elif not entry.is_folder:
                cell.text_label.text = f"📄 {entry.name}"
                cell.detail_text_label.text = "File in this folder — tap to open folder"
            else:
                cell.text_label.text = f"📁 {entry.name}/"
                cell.detail_text_label.text = "Tap to open subfolder"
                cell.accessory_type = "disclosure_indicator"
            return cell

        if not self.selected_roots:
            cell.text_label.text = "My Drive (default)"
            cell.detail_text_label.text = "Tap 'Use This Folder' or '+ Add Root' above"
        elif row < len(self.selected_roots):
            root = self.selected_roots[row]
            cell.text_label.text = f"★ {root.name}"
            cell.detail_text_label.text = f"{root.path}  (tap to remove)"
        else:
            cell.text_label.text = "Clear all (Use My Drive)"
            cell.detail_text_label.text = "Reset to default root"
        return cell

    @ui.in_background
    def tableview_did_select(self, tableview: ui.TableView, section: int, row: int) -> None:
        if section == 0:
            rows = self._section0_rows()
            if row < 0 or row >= len(rows):
                return
            entry = rows[row]
            if entry.identifier == NAV_UP_ID:
                if len(self.folder_stack) > 1:
                    self.folder_stack.pop()
                self.refresh_subfolders()
            elif not entry.is_folder:
                current = self.current_drive_root_folder()
                if current is not None:
                    self.selected_roots = self.root_store.set_single_root(current)
                    self._finish()
            else:
                self.folder_stack.append((entry.identifier, entry.name))
                self.refresh_subfolders()
            return

        if not self.selected_roots:
            return
        if row < len(self.selected_roots):
            self.selected_roots = self.root_store.remove_root(
                self.selected_roots[row].folder_id
            )
        else:
            self.root_store.clear_roots()
            self.selected_roots = []
        self._update_action_buttons()
        self.table.reload_data()


class OrganistaView(ui.View):
    """Main Pythonista view for Organista focused on Google Drive."""

    def __init__(
        self,
        gdrive_source: GoogleDriveSource | None = None,
        picked_store: PickedOrgFilesStore | None = None,
        root_store: DriveRootStore | None = None,
        enable_icloud: bool = False,
        icloud_source: OrgSource | None = None,
    ) -> None:
        super().__init__()
        self.name = "Organista"
        self.background_color = "#ffffff"
        self.frame = (0, 0, 375, 667)

        self.enable_icloud = enable_icloud
        self.icloud_source = (icloud_source or ICloudDriveSource()) if enable_icloud else None
        self.gdrive_source = gdrive_source or GoogleDriveSource()
        self.picked_store = picked_store or PickedOrgFilesStore()
        self.root_store = root_store or DriveRootStore(
            config_dir=self.gdrive_source.auth_store.config_dir
        )
        self.entries: list[OrgFileEntry] = []
        self.nav_stack: list[tuple[str | None, str]] = []
        self.active_picker: DriveFolderPickerView | None = None
        self.showing_detail: bool = False
        self.showing_org_viewport: bool = False
        self.show_all_files: bool = False

        self.auth_button = _make_toolbar_button("Google Sign-In", self._on_auth_tapped)
        self.roots_button = _make_toolbar_button("Roots", self._on_roots_tapped)
        self.pick_button = _make_toolbar_button("Pick File", self._on_pick_file_tapped)
        self.refresh_button = _make_toolbar_button("Refresh", self._on_refresh_tapped)
        self.add_subview(self.auth_button)
        self.add_subview(self.roots_button)
        self.add_subview(self.pick_button)
        self.add_subview(self.refresh_button)

        self.status_label = ui.Label(frame=(12, 50, 351, 22))
        self.status_label.font = ("<system>", 12)
        self.status_label.text_color = "#666666"
        self.status_label.flex = "W"
        self.add_subview(self.status_label)

        self.table = ui.TableView(frame=(0, 76, 375, 220))
        self.table.flex = "W"
        self.table.data_source = self
        self.table.delegate = self
        self.add_subview(self.table)

        self.detail_text = ui.TextView(frame=(0, 302, 375, 365))
        self.detail_text.flex = "WH"
        self.detail_text.editable = False
        self.detail_text.font = ("Menlo", 13)
        self.detail_text.background_color = "#f8f9fa"
        self.add_subview(self.detail_text)

        prefs_store = ViewportPrefsStore(config_dir=self.gdrive_source.auth_store.config_dir)
        self.viewport = OrgViewportView(
            prefs_store=prefs_store,
            on_close=self._on_viewport_closed,
            on_layout_change=self.layout,
        )
        self.viewport.hidden = True
        self.add_subview(self.viewport)

        self.layout()
        self.reset_navigation_to_roots()
        self.refresh_files()

    def layout(self) -> None:
        """Resize toolbar buttons, status label, file table, and detail/viewport panes."""
        width = max(self.width, 320)
        height = max(self.height, 400)
        pad = 12
        gap = 6
        avail = width - (pad * 2) - (gap * 3)

        auth_w = int(avail * 0.32)
        roots_w = int(avail * 0.22)
        pick_w = int(avail * 0.24)
        refresh_w = avail - auth_w - roots_w - pick_w

        x = pad
        self.auth_button.frame = (x, 10, auth_w, 34)
        x += auth_w + gap
        self.roots_button.frame = (x, 10, roots_w, 34)
        x += roots_w + gap
        self.pick_button.frame = (x, 10, pick_w, 34)
        x += pick_w + gap
        self.refresh_button.frame = (x, 10, refresh_w, 34)

        self.status_label.frame = (pad, 50, width - (pad * 2), 22)

        body_top = 76
        remaining = max(height - body_top, 160)
        if self.showing_org_viewport:
            self.detail_text.hidden = True
            self.viewport.hidden = False
            if self.viewport.is_expanded:
                self.table.hidden = True
                self.viewport.frame = (0, body_top, width, remaining)
            else:
                self.table.hidden = False
                table_h = int(remaining * 0.30)
                self.table.frame = (0, body_top, width, table_h)
                detail_top = body_top + table_h + 4
                self.viewport.frame = (0, detail_top, width, max(height - detail_top, 120))
            self.viewport.layout()
        elif self.showing_detail:
            self.table.hidden = False
            self.viewport.hidden = True
            self.detail_text.hidden = False
            table_h = int(remaining * 0.36)
            self.table.frame = (0, body_top, width, table_h)
            detail_top = body_top + table_h + 4
            self.detail_text.frame = (0, detail_top, width, max(height - detail_top, 80))
        else:
            self.table.hidden = False
            self.viewport.hidden = True
            self.detail_text.hidden = True
            self.table.frame = (0, body_top, width, remaining)

        if self.active_picker is not None:
            self.active_picker.frame = self.bounds

    def reset_navigation_to_roots(self) -> None:
        """Reset directory navigation stack according to configured Google Drive roots."""
        roots = self.root_store.load_roots()
        if len(roots) == 0:
            self.nav_stack = [(GoogleDriveSource.MY_DRIVE_ROOT_ID, "My Drive")]
        elif len(roots) == 1:
            self.nav_stack = [(roots[0].folder_id, roots[0].path or roots[0].name)]
        else:
            self.nav_stack = [(None, f"Root Directories ({len(roots)})")]

    def _notify(self, message: str, icon: str = "success") -> None:
        if dialogs is not None and hasattr(dialogs, "hud_alert"):
            try:
                dialogs.hud_alert(message, icon, 1.5)
            except Exception:
                pass

    def _on_viewport_closed(self) -> None:
        self.showing_org_viewport = False
        self.showing_detail = False
        self.layout()

    def _show_entry(self, entry: OrgFileEntry) -> None:
        try:
            if entry.source == self.gdrive_source.name:
                raw = self.gdrive_source.read_org_file(entry.identifier)
            elif self.icloud_source is not None and entry.source == self.icloud_source.name:
                raw = self.icloud_source.read_org_file(entry.identifier)
            else:
                raw = self.picked_store.read_org_file(entry.identifier)
            doc = parse_org(raw)
            self.detail_text.text = format_document_summary(doc)
            self.showing_detail = True
            self.showing_org_viewport = True
            self.viewport.load_document(doc, title=entry.name)
            self.layout()
        except Exception as exc:
            self.showing_org_viewport = False
            self.showing_detail = True
            self.detail_text.text = f"Failed to read {entry.name}:\n{exc}"
            self.layout()

    def refresh_files(self) -> None:
        """Reload current Google Drive directory and top-level picked files."""
        self.showing_org_viewport = False
        picked_entries = self.picked_store.list_org_files()
        is_auth = self.gdrive_source.is_authenticated
        self.auth_button.title = "Google Account" if is_auth else "Google Sign-In"

        if is_auth:
            if not self.nav_stack:
                self.reset_navigation_to_roots()
            current_folder_id, current_label = self.nav_stack[-1]
            nav_entries: list[OrgFileEntry] = []
            if len(self.nav_stack) > 1:
                parent_label = self.nav_stack[-2][1]
                nav_entries.append(
                    OrgFileEntry(
                        name="..",
                        identifier=NAV_UP_ID,
                        source="Navigation",
                        modified_time=f"Back to {parent_label}",
                        is_folder=True,
                    )
                )

            skipped_count = 0
            try:
                if current_folder_id is None:
                    roots = self.root_store.load_roots()
                    direct_files: list[OrgFileEntry] = []
                    root_folders: list[OrgFileEntry] = []
                    for root in roots:
                        items, skipped = self.gdrive_source.inspect_directory(
                            root.folder_id,
                            include_non_org=self.show_all_files,
                        )
                        skipped_count += skipped
                        for item in items:
                            if not item.is_folder:
                                direct_files.append(
                                    OrgFileEntry(
                                        name=f"{root.name} / {item.name}",
                                        identifier=item.identifier,
                                        source=item.source,
                                        modified_time=item.modified_time,
                                        is_folder=False,
                                    )
                                )
                        root_folders.append(
                            OrgFileEntry(
                                name=root.name,
                                identifier=root.folder_id,
                                source=self.gdrive_source.name,
                                modified_time=root.path,
                                is_folder=True,
                            )
                        )
                    drive_entries = direct_files + root_folders
                else:
                    drive_entries, skipped_count = self.gdrive_source.inspect_directory(
                        current_folder_id,
                        include_non_org=self.show_all_files,
                    )

                visible_picked = picked_entries if len(self.nav_stack) == 1 else []
                self.entries = nav_entries + drive_entries + visible_picked

                folder_count = sum(1 for item in drive_entries if item.is_folder)
                file_count = sum(1 for item in drive_entries if not item.is_folder)
                file_label = "file(s)" if self.show_all_files else ".org file(s)"
                status = f"{current_label}: {folder_count} folder(s), {file_count} {file_label}"
                if visible_picked:
                    status += f", {len(visible_picked)} picked"
                if file_count == 0 and skipped_count > 0 and not self.show_all_files:
                    status += f" ({skipped_count} non-.org hidden)"
                self.status_label.text = status

                if not drive_entries and not visible_picked:
                    self.showing_detail = True
                    msg = (
                        f"No subfolders or {'files' if self.show_all_files else '.org files'} "
                        f"in '{current_label}'.\n"
                        "Tap 'Roots' above to choose a different Google Drive root directory."
                    )
                    if skipped_count > 0 and not self.show_all_files:
                        msg += (
                            f"\n\n{skipped_count} non-.org file(s) are hidden. "
                            "Tap 'Google Account' -> 'Show All File Types' to view them."
                        )
                    self.detail_text.text = msg
                else:
                    self.showing_detail = False
                    self.detail_text.text = ""
            except GoogleAuthRequiredError as exc:
                self.entries = picked_entries
                self.showing_detail = True
                self.status_label.text = "Google Drive: session expired or error"
                self.detail_text.text = f"{exc}\n\n{GOOGLE_DRIVE_SETUP_GUIDE}"
            except Exception as exc:
                self.entries = picked_entries
                self.showing_detail = True
                self.status_label.text = "Google Drive: session expired or error"
                self.detail_text.text = f"{exc}\n\n{GOOGLE_DRIVE_SETUP_GUIDE}"
        else:
            self.entries = picked_entries
            self.showing_detail = True
            if picked_entries:
                self.status_label.text = (
                    f"Google Drive (Files mode): {len(picked_entries)} picked .org file(s)"
                )
            else:
                self.status_label.text = "Google Drive: not signed in"
            self.detail_text.text = GOOGLE_DRIVE_SETUP_GUIDE

        self.layout()
        self.table.reload_data()

    def _on_picker_done(self) -> None:
        if self.active_picker is not None:
            self.remove_subview(self.active_picker)
            self.active_picker = None
        self.reset_navigation_to_roots()
        self.refresh_files()

    @ui.in_background
    def _on_roots_tapped(self, sender: object) -> None:
        if not self.gdrive_source.is_authenticated:
            self.showing_org_viewport = False
            self.showing_detail = True
            self.layout()
            self.detail_text.text = (
                "Sign in to Google Drive first to browse and pick Google Drive "
                "root directories.\n\n" + GOOGLE_DRIVE_SETUP_GUIDE
            )
            self._notify("Sign in first", "error")
            return

        if self.active_picker is not None:
            self.remove_subview(self.active_picker)
            self.active_picker = None

        picker = DriveFolderPickerView(
            gdrive_source=self.gdrive_source,
            root_store=self.root_store,
            on_done=self._on_picker_done,
        )
        picker.frame = self.bounds
        picker.flex = "WH"
        self.active_picker = picker
        self.add_subview(picker)
        if hasattr(picker, "bring_to_front"):
            picker.bring_to_front()
        picker.refresh_subfolders()

    @ui.in_background
    def _on_refresh_tapped(self, sender: object) -> None:
        self.refresh_files()

    @ui.in_background
    def _on_pick_file_tapped(self, sender: object) -> None:
        if dialogs is None:
            self.showing_org_viewport = False
            self.showing_detail = True
            self.layout()
            self.detail_text.text = "iOS Files picker requires Pythonista's `dialogs` module."
            return
        try:
            picked = dialogs.pick_document(types=["public.item"])
            if not picked:
                return
            entry = self.picked_store.import_file(picked)
            self.refresh_files()
            self._show_entry(entry)
            self._notify(f"Imported {entry.name}")
        except Exception as exc:
            self.showing_org_viewport = False
            self.showing_detail = True
            self.layout()
            self.detail_text.text = f"Failed to import file:\n{exc}"
            self._notify("Import failed", "error")

    def _run_in_app_oauth(self, config: OAuthClientConfig) -> None:
        self.status_label.text = "Waiting for Google Sign-In..."
        run_loopback_oauth_flow(
            config,
            auth_store=self.gdrive_source.auth_store,
            host_view=self,
        )
        self._notify("Connected to Google Drive")
        self.reset_navigation_to_roots()
        self.refresh_files()

    def _run_external_safari_oauth(self, config: OAuthClientConfig) -> None:
        verifier, challenge = generate_pkce_pair()
        state = secrets.token_urlsafe(24)
        redirect_uri = "http://127.0.0.1:8765"
        auth_url = build_authorization_url(
            client_id=config.client_id,
            redirect_uri=redirect_uri,
            state=state,
            code_challenge=challenge,
        )
        opened = False
        try:
            opened = bool(webbrowser.open(f"safari-{auth_url}"))
        except Exception:
            opened = False
        if not opened:
            webbrowser.open(auth_url)

        pasted = dialogs.text_dialog(
            title="Paste Redirected 127.0.0.1 URL",
            text="",
        )
        if not pasted:
            return
        code = extract_code_from_callback_url(pasted, expected_state=state)
        tokens = exchange_code_for_tokens(
            config=config,
            code=code,
            redirect_uri=redirect_uri,
            code_verifier=verifier,
        )
        self.gdrive_source.auth_store.save_tokens(tokens)
        self._notify("Connected to Google Drive")
        self.reset_navigation_to_roots()
        self.refresh_files()

    @ui.in_background
    def _on_auth_tapped(self, sender: object) -> None:
        if dialogs is None:
            self.showing_org_viewport = False
            self.showing_detail = True
            self.layout()
            self.detail_text.text = "Google Sign-In dialog requires Pythonista's `dialogs` module."
            return

        auth_store = self.gdrive_source.auth_store
        existing_cfg = auth_store.load_client_config()
        toggle_label = "Show .org Files Only" if self.show_all_files else "Show All File Types"
        if existing_cfg is not None:
            options = [
                "Sign in with Google (In-App Safari)",
                "Sign in via External Safari (Paste Redirect URL)",
                "Import credentials.json from Files",
                "Enter Client ID & Secret Manually",
                "Paste Access Token Directly",
            ]
            if self.gdrive_source.is_authenticated:
                options.append(toggle_label)
                options.append("Sign Out (Clear Saved Token)")
        else:
            options = [
                "Import credentials.json from Files (Recommended)",
                "Enter Client ID & Secret Manually",
                "Paste Access Token Directly",
            ]
            if self.gdrive_source.is_authenticated:
                options.append(toggle_label)

        choice = dialogs.list_dialog(title="Google Drive OAuth", items=options)
        if not choice:
            return

        try:
            if choice.startswith("Import credentials.json from Files"):
                picked = dialogs.pick_document(types=["public.json", "public.item"])
                if not picked:
                    return
                raw = Path(picked).read_text(encoding="utf-8")
                cfg = OAuthClientConfig.from_json_text(raw)
                auth_store.save_client_config(cfg)
                self._run_in_app_oauth(cfg)
            elif choice == "Enter Client ID & Secret Manually":
                form = dialogs.form_dialog(
                    title="Google OAuth Desktop Client",
                    fields=[
                        {"type": "text", "key": "client_id", "title": "Client ID"},
                        {"type": "password", "key": "client_secret", "title": "Client Secret"},
                    ],
                )
                if not form:
                    return
                client_id = str(form.get("client_id", "")).strip()
                client_secret = str(form.get("client_secret", "")).strip() or None
                cfg = OAuthClientConfig.from_dict(
                    {"client_id": client_id, "client_secret": client_secret}
                )
                auth_store.save_client_config(cfg)
                self._run_in_app_oauth(cfg)
            elif choice == "Sign in with Google (In-App Safari)":
                if existing_cfg is None:
                    self.showing_org_viewport = False
                    self.showing_detail = True
                    self.layout()
                    self.detail_text.text = "Import credentials.json first."
                    return
                self._run_in_app_oauth(existing_cfg)
            elif choice == "Sign in via External Safari (Paste Redirect URL)":
                if existing_cfg is None:
                    self.showing_org_viewport = False
                    self.showing_detail = True
                    self.layout()
                    self.detail_text.text = "Import credentials.json first."
                    return
                self._run_external_safari_oauth(existing_cfg)
            elif choice == "Paste Access Token Directly":
                token = dialogs.text_dialog(title="Paste Google Drive Access Token", text="")
                if not token or not token.strip():
                    return
                auth_store.save_tokens(OAuthTokenSet(access_token=token.strip()))
                self._notify("Access token saved")
                self.reset_navigation_to_roots()
                self.refresh_files()
            elif choice in ("Show All File Types", "Show .org Files Only"):
                self.show_all_files = not self.show_all_files
                self.refresh_files()
            elif choice == "Sign Out (Clear Saved Token)":
                auth_store.clear_tokens()
                self._notify("Signed out")
                self.reset_navigation_to_roots()
                self.refresh_files()
        except Exception as exc:
            self.showing_org_viewport = False
            self.showing_detail = True
            self.layout()
            self.status_label.text = "Google Drive: OAuth error"
            self.detail_text.text = f"OAuth error:\n{exc}\n\n{GOOGLE_DRIVE_SETUP_GUIDE}"
            self._notify("OAuth error", "error")

    def tableview_number_of_rows(self, tableview: ui.TableView, section: int) -> int:
        return len(self.entries)

    def tableview_cell_for_row(
        self, tableview: ui.TableView, section: int, row: int
    ) -> ui.TableViewCell:
        cell = ui.TableViewCell("subtitle")
        entry = self.entries[row]
        if entry.identifier == NAV_UP_ID:
            cell.text_label.text = "⬅️ .."
            cell.detail_text_label.text = entry.modified_time or "Parent directory"
        elif entry.is_folder:
            cell.text_label.text = f"📁 {entry.name}/"
            cell.detail_text_label.text = entry.modified_time or "Google Drive Folder"
            cell.accessory_type = "disclosure_indicator"
        else:
            cell.text_label.text = entry.name
            cell.detail_text_label.text = entry.modified_time or entry.source
        return cell

    @ui.in_background
    def tableview_did_select(self, tableview: ui.TableView, section: int, row: int) -> None:
        entry = self.entries[row]
        if entry.identifier == NAV_UP_ID:
            if len(self.nav_stack) > 1:
                self.nav_stack.pop()
            self.refresh_files()
        elif entry.is_folder:
            cur_id, cur_label = self.nav_stack[-1]
            if cur_id is None:
                next_label = entry.modified_time or entry.name
            else:
                next_label = f"{cur_label} / {entry.name}"
            self.nav_stack.append((entry.identifier, next_label))
            self.status_label.text = f"Opening {entry.name}..."
            self.refresh_files()
        else:
            self._show_entry(entry)


def launch() -> OrganistaView:
    """Create and present the Organista UI."""
    view = OrganistaView()
    view.present("sheet")
    return view
