"""Tests for iCloudDriveSource, PickedOrgFilesStore, and GoogleDriveSource."""

from __future__ import annotations

import io
import json
import time
from pathlib import Path
from unittest.mock import patch

import pytest

from organista.gdrive_auth import (
    GoogleAuthRequiredError,
    GoogleAuthStore,
    OAuthClientConfig,
    OAuthTokenSet,
)
from organista.sources import GoogleDriveSource, ICloudDriveSource, PickedOrgFilesStore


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


def test_google_drive_source_requires_token(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("ORGANISTA_GDRIVE_TOKEN", raising=False)
    store = GoogleAuthStore(config_dir=tmp_path, use_keychain=False)
    source = GoogleDriveSource(access_token=None, auth_store=store)
    assert not source.is_authenticated
    with pytest.raises(GoogleAuthRequiredError, match="Not signed in to Google Drive"):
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
    assert source.is_authenticated
    with patch("urllib.request.urlopen", side_effect=fake_urlopen):
        entries = source.list_org_files()
        assert len(entries) == 1
        assert entries[0].name == "notes.org"
        assert entries[0].identifier == "file-1"
        content = source.read_org_file("file-1")
        assert content == "* TODO From Drive\n"


def test_google_drive_source_auto_refreshes_expired_token(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("ORGANISTA_GDRIVE_TOKEN", raising=False)
    store = GoogleAuthStore(config_dir=tmp_path, use_keychain=False)
    store.save_client_config(OAuthClientConfig(client_id="cid", client_secret="csec"))
    store.save_tokens(
        OAuthTokenSet(
            access_token="expired-token",
            refresh_token="refresh-123",
            expires_at=time.time() - 10,
        )
    )

    list_payload = json.dumps(
        {"files": [{"id": "drive-1", "name": "agenda.org", "modifiedTime": "2026-12-30T00:00:00Z"}]}
    ).encode("utf-8")
    refresh_payload = json.dumps(
        {"access_token": "fresh-token", "expires_in": 3600}
    ).encode("utf-8")

    def fake_urlopen(req, timeout=15.0):
        if "oauth2.googleapis.com/token" in req.full_url:
            return io.BytesIO(refresh_payload)
        assert req.headers["Authorization"] == "Bearer fresh-token"
        return io.BytesIO(list_payload)

    source = GoogleDriveSource(auth_store=store)
    with patch("urllib.request.urlopen", side_effect=fake_urlopen):
        entries = source.list_org_files()

    assert [e.name for e in entries] == ["agenda.org"]
    updated = store.load_tokens()
    assert updated is not None
    assert updated.access_token == "fresh-token"
    assert updated.refresh_token == "refresh-123"


def test_picked_org_files_store(tmp_path: Path) -> None:
    incoming = tmp_path / "incoming"
    incoming.mkdir()
    src = incoming / "tasks.org"
    src.write_text("* TODO Picked task\n", encoding="utf-8")

    store = PickedOrgFilesStore(cache_dir=tmp_path / "cache")
    assert store.list_org_files() == []

    entry = store.import_file(src)
    assert entry.name == "tasks.org"
    assert entry.source == PickedOrgFilesStore.SOURCE_LABEL
    assert entry.modified_time is not None

    listed = store.list_org_files()
    assert [e.name for e in listed] == ["tasks.org"]
    assert store.read_org_file(listed[0].identifier) == "* TODO Picked task\n"
