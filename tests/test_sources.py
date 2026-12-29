"""Tests for iCloudDriveSource and GoogleDriveSource."""

from __future__ import annotations

import io
import json
from pathlib import Path
from unittest.mock import patch

import pytest

from organista.sources import GoogleDriveSource, ICloudDriveSource


def test_icloud_source_lists_and_reads_org_files(tmp_path: Path) -> None:
    (tmp_path / "inbox.org").write_text("* TODO Inbox item\n", encoding="utf-8")
    nested = tmp_path / "projects"
    nested.mkdir()
    (nested / "app.org").write_text("* Build Organista\n", encoding="utf-8")
    (nested / "ignore.txt").write_text("not an org file", encoding="utf-8")
    hidden = tmp_path / ".git"
    hidden.mkdir()
    (hidden / "hidden.org").write_text("* Should be ignored\n", encoding="utf-8")

    source = ICloudDriveSource(root_dir=tmp_path)
    entries = source.list_org_files()

    assert [e.name for e in entries] == ["inbox.org", "projects/app.org"]
    assert source.read_org_file(entries[0].identifier) == "* TODO Inbox item\n"


def test_google_drive_source_requires_token(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ORGANISTA_GDRIVE_TOKEN", raising=False)
    source = GoogleDriveSource(access_token=None)
    with pytest.raises(RuntimeError, match="Missing Google Drive OAuth2 access token"):
        source.list_org_files()


def test_google_drive_source_lists_and_reads_with_mock_http() -> None:
    list_payload = json.dumps(
        {
            "files": [
                {"id": "file-1", "name": "notes.org", "modifiedTime": "2026-12-29T10:00:00Z"},
                {"id": "file-2", "name": "notes.org.bak", "modifiedTime": "2026-12-29T09:00:00Z"},
            ]
        }
    ).encode("utf-8")

    def fake_urlopen(req, timeout=15.0):
        assert req.headers["Authorization"] == "Bearer test-token"
        if "alt=media" in req.full_url:
            return io.BytesIO(b"* TODO From Drive\n")
        return io.BytesIO(list_payload)

    source = GoogleDriveSource(access_token="test-token")
    with patch("urllib.request.urlopen", side_effect=fake_urlopen):
        entries = source.list_org_files()
        assert len(entries) == 1
        assert entries[0].name == "notes.org"
        assert entries[0].identifier == "file-1"
        content = source.read_org_file("file-1")
        assert content == "* TODO From Drive\n"
