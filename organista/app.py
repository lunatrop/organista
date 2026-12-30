"""Pythonista iOS UI for browsing and reading Org-mode files from Google Drive."""

from __future__ import annotations

import secrets
import webbrowser
from pathlib import Path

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
from organista.org_parser import OrgDocument, parse_org
from organista.sources import (
    GoogleDriveSource,
    ICloudDriveSource,
    OrgFileEntry,
    OrgSource,
    PickedOrgFilesStore,
)

try:
    import dialogs  # type: ignore[import-not-found]
except ImportError:  # pragma: no cover
    dialogs = None

GOOGLE_DRIVE_SETUP_GUIDE = """Google Drive Setup Guide
========================

Option 1 — Instant (No OAuth Setup)
  1. Tap 'Pick .org File' above.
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


def _make_toolbar_button(title: str, action: object) -> ui.Button:
    btn = ui.Button(title=title, action=action)
    btn.corner_radius = 6
    btn.background_color = "#eef3fc"
    btn.tint_color = "#1a73e8"
    btn.font = ("<system-bold>", 13)
    return btn


class OrganistaView(ui.View):
    """Main Pythonista view for Organista focused on Google Drive."""

    def __init__(
        self,
        gdrive_source: GoogleDriveSource | None = None,
        picked_store: PickedOrgFilesStore | None = None,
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
        self.entries: list[OrgFileEntry] = []

        self.auth_button = _make_toolbar_button("Google Sign-In", self._on_auth_tapped)
        self.pick_button = _make_toolbar_button("Pick .org File", self._on_pick_file_tapped)
        self.refresh_button = _make_toolbar_button("Refresh", self._on_refresh_tapped)
        self.add_subview(self.auth_button)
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

        self.layout()
        self.refresh_files()

    def layout(self) -> None:
        """Resize toolbar buttons, status label, file table, and detail pane."""
        width = max(self.width, 320)
        height = max(self.height, 400)
        pad = 12
        gap = 8
        avail = width - (pad * 2) - (gap * 2)

        auth_w = int(avail * 0.42)
        pick_w = int(avail * 0.36)
        refresh_w = avail - auth_w - pick_w

        self.auth_button.frame = (pad, 10, auth_w, 34)
        self.pick_button.frame = (pad + auth_w + gap, 10, pick_w, 34)
        self.refresh_button.frame = (pad + auth_w + gap + pick_w + gap, 10, refresh_w, 34)

        self.status_label.frame = (pad, 50, width - (pad * 2), 22)

        body_top = 76
        remaining = max(height - body_top, 160)
        table_h = int(remaining * 0.38)
        self.table.frame = (0, body_top, width, table_h)
        detail_top = body_top + table_h + 4
        self.detail_text.frame = (0, detail_top, width, max(height - detail_top, 80))

    def _notify(self, message: str, icon: str = "success") -> None:
        if dialogs is not None and hasattr(dialogs, "hud_alert"):
            try:
                dialogs.hud_alert(message, icon, 1.5)
            except Exception:
                pass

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
        except Exception as exc:
            self.detail_text.text = f"Failed to read {entry.name}:\n{exc}"

    def refresh_files(self) -> None:
        """Reload picked files and, when authenticated, Google Drive API files."""
        picked_entries = self.picked_store.list_org_files()
        is_auth = self.gdrive_source.is_authenticated
        self.auth_button.title = "Google Account" if is_auth else "Google Sign-In"

        if is_auth:
            try:
                drive_entries = self.gdrive_source.list_org_files()
                self.entries = drive_entries + picked_entries
                if picked_entries:
                    self.status_label.text = (
                        f"Google Drive: {len(drive_entries)} API file(s), "
                        f"{len(picked_entries)} picked"
                    )
                else:
                    self.status_label.text = f"Google Drive: {len(drive_entries)} .org file(s)"
                self.detail_text.text = (
                    "" if self.entries else "No .org files found in Google Drive."
                )
            except GoogleAuthRequiredError as exc:
                self.entries = picked_entries
                self.status_label.text = "Google Drive: session expired or error"
                self.detail_text.text = f"{exc}\n\n{GOOGLE_DRIVE_SETUP_GUIDE}"
            except Exception as exc:
                self.entries = picked_entries
                self.status_label.text = "Google Drive: session expired or error"
                self.detail_text.text = f"{exc}\n\n{GOOGLE_DRIVE_SETUP_GUIDE}"
        else:
            self.entries = picked_entries
            if picked_entries:
                self.status_label.text = (
                    f"Google Drive (Files mode): {len(picked_entries)} picked .org file(s)"
                )
            else:
                self.status_label.text = "Google Drive: not signed in"
            self.detail_text.text = GOOGLE_DRIVE_SETUP_GUIDE

        self.table.reload_data()

    @ui.in_background
    def _on_refresh_tapped(self, sender: object) -> None:
        self.refresh_files()

    @ui.in_background
    def _on_pick_file_tapped(self, sender: object) -> None:
        if dialogs is None:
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
        self.refresh_files()

    @ui.in_background
    def _on_auth_tapped(self, sender: object) -> None:
        if dialogs is None:
            self.detail_text.text = "Google Sign-In dialog requires Pythonista's `dialogs` module."
            return

        auth_store = self.gdrive_source.auth_store
        existing_cfg = auth_store.load_client_config()
        if existing_cfg is not None:
            options = [
                "Sign in with Google (In-App Safari)",
                "Sign in via External Safari (Paste Redirect URL)",
                "Import credentials.json from Files",
                "Enter Client ID & Secret Manually",
                "Paste Access Token Directly",
            ]
            if self.gdrive_source.is_authenticated:
                options.append("Sign Out (Clear Saved Token)")
        else:
            options = [
                "Import credentials.json from Files (Recommended)",
                "Enter Client ID & Secret Manually",
                "Paste Access Token Directly",
            ]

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
                    self.detail_text.text = "Import credentials.json first."
                    return
                self._run_in_app_oauth(existing_cfg)
            elif choice == "Sign in via External Safari (Paste Redirect URL)":
                if existing_cfg is None:
                    self.detail_text.text = "Import credentials.json first."
                    return
                self._run_external_safari_oauth(existing_cfg)
            elif choice == "Paste Access Token Directly":
                token = dialogs.text_dialog(title="Paste Google Drive Access Token", text="")
                if not token or not token.strip():
                    return
                auth_store.save_tokens(OAuthTokenSet(access_token=token.strip()))
                self._notify("Access token saved")
                self.refresh_files()
            elif choice == "Sign Out (Clear Saved Token)":
                auth_store.clear_tokens()
                self._notify("Signed out")
                self.refresh_files()
        except Exception as exc:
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
        cell.text_label.text = entry.name
        cell.detail_text_label.text = entry.modified_time or entry.source
        return cell

    def tableview_did_select(self, tableview: ui.TableView, section: int, row: int) -> None:
        self._show_entry(self.entries[row])


def launch() -> OrganistaView:
    """Create and present the Organista UI."""
    view = OrganistaView()
    view.present("sheet")
    return view
