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
        if "name contains '.org'" not in query:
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
        folder_cell = view.tableview_cell_for_row(view.table, 0, 0)
        assert folder_cell.text_label.text == "📁 org/"
        assert folder_cell.accessory_type == "disclosure_indicator"

        file_cell = view.tableview_cell_for_row(view.table, 0, 1)
        assert file_cell.text_label.text == "index.org"

        # Drill into org/
        view.tableview_did_select(view.table, 0, 0)
        assert [e.name for e in view.entries] == ["..", "tasks.org"]
        up_cell = view.tableview_cell_for_row(view.table, 0, 0)
        assert up_cell.text_label.text == "⬅️ .."

        # Open tasks.org
        view.tableview_did_select(view.table, 0, 1)
        assert "# Org Tasks" in view.detail_text.text
        assert "[TODO] Read folder" in view.detail_text.text

        # Navigate back to My Drive
        view.tableview_did_select(view.table, 0, 0)
        assert [e.name for e in view.entries] == ["org", "index.org"]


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

        # Open picker and select Notes as the only root
        view._on_roots_tapped(None)
        picker = view.active_picker
        assert isinstance(picker, DriveFolderPickerView)
        assert picker in view.subviews
        assert picker.tableview_number_of_sections(picker.table) == 2

        picker.tableview_did_select(picker.table, 0, 0)  # Open Notes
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
        assert picker.add_button.title == "✓ Remove Folder"
        picker._on_done_tapped(None)

        assert [r.name for r in root_store.load_roots()] == ["Notes", "Work"]
        assert [e.name for e in view.entries] == ["Notes", "Work"]
