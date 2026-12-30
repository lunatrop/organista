"""Smoke tests for the Google Drive-focused Pythonista UI using the local ui stub."""

from __future__ import annotations

import io
import json
import sys
import urllib.parse
from pathlib import Path
from unittest.mock import patch

import pytest

# Ensure tests/stubs is on sys.path so `import ui` resolves on Linux.
STUBS_DIR = str(Path(__file__).resolve().parent / "stubs")
if STUBS_DIR not in sys.path:
    sys.path.insert(0, STUBS_DIR)

import ui  # noqa: E402

from organista.app import (  # noqa: E402
    GOOGLE_DRIVE_SETUP_GUIDE,
    DriveFolderPickerView,
    OrganistaView,
)
from organista.gdrive_auth import GoogleAuthStore  # noqa: E402
from organista.sources import (  # noqa: E402
    DriveRootStore,
    GoogleDriveSource,
    PickedOrgFilesStore,
)


def _mock_drive_urlopen(tree: dict[str, list[dict[str, object]]], file_contents: dict[str, bytes]):
    def fake_urlopen(req, timeout=15.0):
        url = req.full_url
        if "alt=media" in url:
            file_id = urllib.parse.unquote(url.split("/files/")[1].split("?")[0])
            return io.BytesIO(file_contents[file_id])
        query = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)["q"][0]
        parent_id = "root"
        for candidate in tree:
            if f"'{candidate}' in parents" in query:
                parent_id = candidate
                break
        items = tree.get(parent_id, [])
        if "mimeType = 'application/vnd.google-apps.folder'" in query:
            items = [
                item
                for item in items
                if item.get("mimeType") == GoogleDriveSource.FOLDER_MIME_TYPE
            ]
        return io.BytesIO(json.dumps({"files": items}).encode("utf-8"))

    return fake_urlopen


def test_default_view_disables_icloud_and_shows_setup_guide(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("ORGANISTA_GDRIVE_TOKEN", raising=False)
    auth_store = GoogleAuthStore(config_dir=tmp_path / "auth", use_keychain=False)
    picked_store = PickedOrgFilesStore(cache_dir=tmp_path / "picked")
    view = OrganistaView(
        gdrive_source=GoogleDriveSource(auth_store=auth_store),
        picked_store=picked_store,
    )

    assert not view.enable_icloud
    assert view.icloud_source is None
    assert not any(isinstance(sub, ui.SegmentedControl) for sub in view.subviews)
    assert "not signed in" in view.status_label.text.lower()
    assert view.detail_text.text == GOOGLE_DRIVE_SETUP_GUIDE
    assert view.auth_button.title == "Google Sign-In"
    assert view.entries == []


def test_view_lists_and_opens_picked_org_file(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("ORGANISTA_GDRIVE_TOKEN", raising=False)
    src = tmp_path / "demo.org"
    src.write_text("#+TITLE: Demo\n* TODO Test UI :ios:\nBody\n", encoding="utf-8")

    auth_store = GoogleAuthStore(config_dir=tmp_path / "auth", use_keychain=False)
    picked_store = PickedOrgFilesStore(cache_dir=tmp_path / "picked")
    picked_store.import_file(src)

    view = OrganistaView(
        gdrive_source=GoogleDriveSource(auth_store=auth_store),
        picked_store=picked_store,
    )

    assert len(view.entries) == 1
    assert view.tableview_number_of_rows(view.table, 0) == 1
    cell = view.tableview_cell_for_row(view.table, 0, 0)
    assert cell.text_label.text == "demo.org"

    view.tableview_did_select(view.table, 0, 0)
    assert "# Demo" in view.detail_text.text
    assert "[TODO] Test UI" in view.detail_text.text


def test_view_lists_and_opens_google_drive_file_when_authenticated(tmp_path: Path) -> None:
    auth_store = GoogleAuthStore(config_dir=tmp_path / "auth", use_keychain=False)
    picked_store = PickedOrgFilesStore(cache_dir=tmp_path / "picked")
    list_payload = json.dumps(
        {
            "files": [
                {"id": "drive-42", "name": "remote.org", "modifiedTime": "2026-12-30T00:00:00Z"}
            ]
        }
    ).encode("utf-8")

    def fake_urlopen(req, timeout=15.0):
        if "alt=media" in req.full_url:
            return io.BytesIO(b"#+TITLE: Remote Notes\n* NEXT Sync Drive\n")
        return io.BytesIO(list_payload)

    with patch("urllib.request.urlopen", side_effect=fake_urlopen):
        view = OrganistaView(
            gdrive_source=GoogleDriveSource(access_token="tok-ok", auth_store=auth_store),
            picked_store=picked_store,
        )
        assert view.auth_button.title == "Google Account"
        assert [e.name for e in view.entries] == ["remote.org"]
        view.tableview_did_select(view.table, 0, 0)

    assert "# Remote Notes" in view.detail_text.text
    assert "[NEXT] Sync Drive" in view.detail_text.text


def test_view_directory_drill_down_and_parent_navigation(tmp_path: Path) -> None:
    auth_store = GoogleAuthStore(config_dir=tmp_path / "auth", use_keychain=False)
    picked_store = PickedOrgFilesStore(cache_dir=tmp_path / "picked")
    tree = {
        "root": [
            {"id": "dir-org", "name": "org", "mimeType": GoogleDriveSource.FOLDER_MIME_TYPE},
            {"id": "file-root", "name": "index.org", "mimeType": "text/plain"},
        ],
        "dir-org": [
            {"id": "file-sub", "name": "tasks.org", "mimeType": "text/plain"},
        ],
    }
    contents = {
        "file-sub": b"#+TITLE: Org Tasks\n* TODO Read folder\n",
    }

    with patch("urllib.request.urlopen", side_effect=_mock_drive_urlopen(tree, contents)):
        view = OrganistaView(
            gdrive_source=GoogleDriveSource(access_token="tok", auth_store=auth_store),
            picked_store=picked_store,
        )
        # Files are listed before folders, and detail pane is hidden until a file is opened
        assert view.detail_text.hidden is True
        file_cell = view.tableview_cell_for_row(view.table, 0, 0)
        assert file_cell.text_label.text == "index.org"

        folder_cell = view.tableview_cell_for_row(view.table, 0, 1)
        assert folder_cell.text_label.text == "📁 org/"
        assert folder_cell.accessory_type == "disclosure_indicator"

        # Drill into org/
        view.tableview_did_select(view.table, 0, 1)
        assert [e.name for e in view.entries] == ["..", "tasks.org"]
        assert view.detail_text.hidden is True
        up_cell = view.tableview_cell_for_row(view.table, 0, 0)
        assert up_cell.text_label.text == "⬅️ .."

        # Open tasks.org -> reveals formatted viewport (hiding plain detail_text)
        view.tableview_did_select(view.table, 0, 1)
        assert view.viewport.hidden is False
        assert view.detail_text.hidden is True
        assert "Org Tasks" in view.viewport.webview.html
        assert "TODO" in view.viewport.webview.html
        assert "Read folder" in view.viewport.webview.html

        # Navigate back to My Drive -> hides viewport and detail pane again
        view.tableview_did_select(view.table, 0, 0)
        assert view.viewport.hidden is True
        assert view.detail_text.hidden is True
        assert [e.name for e in view.entries] == ["index.org", "org"]


def test_folder_picker_sets_single_and_multiple_roots(tmp_path: Path) -> None:
    auth_store = GoogleAuthStore(config_dir=tmp_path / "auth", use_keychain=False)
    root_store = DriveRootStore(config_dir=tmp_path / "auth")
    picked_store = PickedOrgFilesStore(cache_dir=tmp_path / "picked")
    tree = {
        "root": [
            {"id": "dir-notes", "name": "Notes", "mimeType": GoogleDriveSource.FOLDER_MIME_TYPE},
            {"id": "dir-work", "name": "Work", "mimeType": GoogleDriveSource.FOLDER_MIME_TYPE},
        ],
        "dir-notes": [
            {"id": "file-n", "name": "notes.org", "mimeType": "text/plain"},
        ],
        "dir-work": [
            {"id": "file-w", "name": "work.org", "mimeType": "text/plain"},
        ],
    }

    with patch("urllib.request.urlopen", side_effect=_mock_drive_urlopen(tree, {})):
        view = OrganistaView(
            gdrive_source=GoogleDriveSource(access_token="tok", auth_store=auth_store),
            picked_store=picked_store,
            root_store=root_store,
        )

        # Open picker and drill into Notes -> preview .org file is shown
        view._on_roots_tapped(None)
        picker = view.active_picker
        assert isinstance(picker, DriveFolderPickerView)
        assert picker in view.subviews
        assert picker.tableview_number_of_sections(picker.table) == 2

        picker.tableview_did_select(picker.table, 0, 0)  # Open Notes
        assert [e.name for e in picker.preview_files] == ["notes.org"]
        preview_cell = picker.tableview_cell_for_row(picker.table, 0, 1)
        assert preview_cell.text_label.text == "📄 notes.org"
        assert "1 .org" in picker.path_label.text

        picker._on_only_tapped(None)
        assert view.active_picker is None
        assert [r.folder_id for r in root_store.load_roots()] == ["dir-notes"]
        assert [e.name for e in view.entries] == ["notes.org"]

        # Open picker again, add Work as a second root, and tap Done
        view._on_roots_tapped(None)
        picker = view.active_picker
        assert picker is not None
        picker.tableview_did_select(picker.table, 0, 1)  # Open Work
        picker._on_add_tapped(None)
        assert picker.add_button.title == "✓ Root Added"
        picker._on_done_tapped(None)

        assert [r.name for r in root_store.load_roots()] == ["Notes", "Work"]
        assert [e.name for e in view.entries] == [
            "Notes / notes.org",
            "Work / work.org",
            "Notes",
            "Work",
        ]


def test_view_shows_hidden_non_org_hint_when_folder_has_only_other_files(tmp_path: Path) -> None:
    auth_store = GoogleAuthStore(config_dir=tmp_path / "auth", use_keychain=False)
    picked_store = PickedOrgFilesStore(cache_dir=tmp_path / "picked")
    tree = {
        "root": [
            {"id": "f-1", "name": "readme.txt", "mimeType": "text/plain"},
            {"id": "f-2", "name": "draft.md", "mimeType": "text/markdown"},
        ],
    }

    with patch("urllib.request.urlopen", side_effect=_mock_drive_urlopen(tree, {})):
        view = OrganistaView(
            gdrive_source=GoogleDriveSource(access_token="tok", auth_store=auth_store),
            picked_store=picked_store,
        )
        assert view.showing_detail is True
        assert view.detail_text.hidden is False
        assert view.viewport.hidden is True
        assert "2 non-.org hidden" in view.status_label.text
        assert "Show All File Types" in view.detail_text.text

        # Toggle show_all_files and refresh
        view.show_all_files = True
        view.refresh_files()
        assert [e.name for e in view.entries] == ["draft.md", "readme.txt"]
        assert view.detail_text.hidden is True


def test_viewport_word_wrap_search_filter_and_external_links(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("ORGANISTA_GDRIVE_TOKEN", raising=False)
    src = tmp_path / "notes.org"
    src.write_text(
        "#+TITLE: Study Notes\n"
        "* TODO First item :work:\n"
        "  Review alpha and [[https://example.com][Example]].\n"
        "* DONE Second item :home:\n"
        "  Another alpha mention.\n",
        encoding="utf-8",
    )

    auth_store = GoogleAuthStore(config_dir=tmp_path / "auth", use_keychain=False)
    picked_store = PickedOrgFilesStore(cache_dir=tmp_path / "picked")
    picked_store.import_file(src)

    view = OrganistaView(
        gdrive_source=GoogleDriveSource(auth_store=auth_store),
        picked_store=picked_store,
    )
    view.tableview_did_select(view.table, 0, 0)
    vp = view.viewport
    assert vp.hidden is False
    assert view.table.hidden is False
    assert '<body class="wrap-on">' in vp.webview.html

    # Toggle word wrap and confirm persistence in a fresh view
    vp._on_wrap_tapped(None)
    assert vp.word_wrap is False
    assert vp.wrap_button.title == "Wrap: OFF"
    assert '<body class="wrap-off">' in vp.webview.html

    view2 = OrganistaView(
        gdrive_source=GoogleDriveSource(auth_store=auth_store),
        picked_store=picked_store,
    )
    assert view2.viewport.word_wrap is False

    # Open search bar -> auto-expands viewport (hides file table)
    vp._on_search_tapped(None)
    assert vp.search_visible is True
    assert view.table.hidden is True
    assert vp.search_field.hidden is False

    # Type live query and step prev/next
    vp.search_field.text = "alpha"
    vp.textfield_did_change(vp.search_field)
    assert vp.match_count == 2
    assert vp.match_label.text == "1/2"
    assert 'id="org-hit-0" class="org-hit org-hit-active"' in vp.webview.html

    vp._on_next_tapped(None)
    assert vp.match_label.text == "2/2"
    assert 'id="org-hit-1" class="org-hit org-hit-active"' in vp.webview.html

    vp._on_prev_tapped(None)
    assert vp.match_label.text == "1/2"

    # Filter mode with Orgzly query
    vp.search_field.text = "i.todo"
    vp.textfield_did_change(vp.search_field)
    vp._on_filter_tapped(None)
    assert vp.filter_headings is True
    assert vp.filter_button.title == "All"
    assert "First item" in vp.webview.html
    assert "Second item" not in vp.webview.html

    # Fold / unfold button
    vp._on_fold_tapped(None)
    assert vp.fold_all is True
    assert vp.fold_button.title == "Unfold"

    # Closing search restores split view and clears hidden filter
    vp._on_search_tapped(None)
    assert vp.search_visible is False
    assert view.table.hidden is False
    assert vp.search_query == ""
    assert vp.filter_headings is False
    assert "Second item" in vp.webview.html

    # External link opens in browser; internal/about URL stays in WebView
    with patch("organista.viewport.webbrowser.open") as mock_open:
        assert vp.webview_should_start_load(vp.webview, "https://example.com") is False
        mock_open.assert_called_once_with("https://example.com")
        assert vp.webview_should_start_load(vp.webview, "about:blank") is True

    # Close viewport button returns to file list
    vp._on_close_tapped(None)
    assert vp.hidden is True
    assert view.detail_text.hidden is True
    assert view.table.hidden is False
