"""Smoke tests for the Google Drive-focused Pythonista UI using the local ui stub."""

from __future__ import annotations

import io
import json
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

# Ensure tests/stubs is on sys.path so `import ui` resolves on Linux.
STUBS_DIR = str(Path(__file__).resolve().parent / "stubs")
if STUBS_DIR not in sys.path:
    sys.path.insert(0, STUBS_DIR)

import ui  # noqa: E402

from organista.app import GOOGLE_DRIVE_SETUP_GUIDE, OrganistaView  # noqa: E402
from organista.gdrive_auth import GoogleAuthStore  # noqa: E402
from organista.sources import GoogleDriveSource, PickedOrgFilesStore  # noqa: E402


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
            gdrive_source=GoogleDriveSource(access_token="tok-ok"),
            picked_store=picked_store,
        )
        assert view.auth_button.title == "Google Account"
        assert [e.name for e in view.entries] == ["remote.org"]
        view.tableview_did_select(view.table, 0, 0)

    assert "# Remote Notes" in view.detail_text.text
    assert "[NEXT] Sync Drive" in view.detail_text.text
