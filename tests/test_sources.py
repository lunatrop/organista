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
from organista.sources import (
    DriveRootFolder,
    DriveRootStore,
    GoogleDriveSource,
    ICloudDriveSource,
    PickedOrgFilesStore,
)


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
            assert "supportsAllDrives=true" in req.full_url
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


def test_drive_root_store_roundtrip(tmp_path: Path) -> None:
    store = DriveRootStore(config_dir=tmp_path)
    assert store.load_roots() == []

    work = DriveRootFolder(folder_id="f-work", name="Work", path="My Drive / Work")
    notes = DriveRootFolder(folder_id="f-notes", name="Notes", path="My Drive / Notes")
    updated_work = DriveRootFolder(folder_id="f-work", name="Work", path="My Drive / Jobs / Work")

    assert store.add_root(work) == [work]
    assert store.add_root(notes) == [work, notes]
    assert store.add_root(updated_work) == [updated_work, notes]
    assert store.load_roots() == [updated_work, notes]

    assert store.remove_root("f-work") == [notes]
    assert store.load_roots() == [notes]

    assert store.set_single_root(work) == [work]
    assert store.load_roots() == [work]

    store.clear_roots()
    assert store.load_roots() == []


def test_google_drive_list_subfolders_resolves_shortcuts() -> None:
    payload = json.dumps(
        {
            "files": [
                {
                    "id": "folder-b",
                    "name": "Zeta",
                    "mimeType": GoogleDriveSource.FOLDER_MIME_TYPE,
                },
                {
                    "id": "shortcut-1",
                    "name": "Alpha",
                    "mimeType": GoogleDriveSource.SHORTCUT_MIME_TYPE,
                    "shortcutDetails": {
                        "targetId": "target-alpha",
                        "targetMimeType": GoogleDriveSource.FOLDER_MIME_TYPE,
                    },
                },
                {
                    "id": "shortcut-file",
                    "name": "ignored.org",
                    "mimeType": GoogleDriveSource.SHORTCUT_MIME_TYPE,
                    "shortcutDetails": {
                        "targetId": "target-file",
                        "targetMimeType": "text/plain",
                    },
                },
                {
                    "id": "file-1",
                    "name": "todo.org",
                    "mimeType": "text/plain",
                },
            ]
        }
    ).encode("utf-8")

    source = GoogleDriveSource(access_token="tok")
    with patch("urllib.request.urlopen", return_value=io.BytesIO(payload)):
        folders = source.list_subfolders("root")

    assert [(f.name, f.identifier, f.is_folder) for f in folders] == [
        ("Alpha", "target-alpha", True),
        ("Zeta", "folder-b", True),
    ]


def test_google_drive_list_directory_contents_sorts_files_first_without_name_filter() -> None:
    payload = json.dumps(
        {
            "files": [
                {"id": "file-z", "name": "zebra.org", "mimeType": "text/plain"},
                {
                    "id": "dir-b",
                    "name": "Projects",
                    "mimeType": GoogleDriveSource.FOLDER_MIME_TYPE,
                },
                {"id": "file-a", "name": "agenda.org", "mimeType": "text/plain"},
                {"id": "file-arc", "name": "old.org_archive", "mimeType": "text/plain"},
                {"id": "file-txt", "name": "notes.org.txt", "mimeType": "text/plain"},
                {
                    "id": "file-ext",
                    "name": "Journal",
                    "mimeType": "text/plain",
                    "fileExtension": "org",
                },
                {"id": "file-bad", "name": "readme.txt", "mimeType": "text/plain"},
                {
                    "id": "dir-a",
                    "name": "Archive",
                    "mimeType": GoogleDriveSource.FOLDER_MIME_TYPE,
                },
            ]
        }
    ).encode("utf-8")

    captured_queries: list[str] = []

    def fake_urlopen(req, timeout=15.0):
        import urllib.parse

        query = urllib.parse.parse_qs(urllib.parse.urlsplit(req.full_url).query)
        captured_queries.append(query["q"][0])
        assert query["pageSize"] == ["1000"]
        return io.BytesIO(payload)

    source = GoogleDriveSource(access_token="tok")
    with patch("urllib.request.urlopen", side_effect=fake_urlopen):
        entries = source.list_directory_contents("root")
        inspected_entries, skipped = source.inspect_directory("root", include_non_org=False)
        all_entries, all_skipped = source.inspect_directory("root", include_non_org=True)

    for q in captured_queries:
        assert "name contains '.org'" not in q
        assert "'root' in parents" in q
        assert "trashed = false" in q

    expected_org_first = [
        ("agenda.org", False),
        ("Journal", False),
        ("notes.org.txt", False),
        ("old.org_archive", False),
        ("zebra.org", False),
        ("Archive", True),
        ("Projects", True),
    ]
    assert [(e.name, e.is_folder) for e in entries] == expected_org_first
    assert [(e.name, e.is_folder) for e in inspected_entries] == expected_org_first
    assert skipped == 1

    assert all_skipped == 0
    assert any(e.name == "readme.txt" and not e.is_folder for e in all_entries)


def test_google_drive_read_org_file_falls_back_to_export_for_google_docs() -> None:
    import urllib.error

    calls: list[str] = []

    def fake_urlopen(req, timeout=15.0):
        calls.append(req.full_url)
        if "alt=media" in req.full_url:
            raise urllib.error.HTTPError(
                url=req.full_url,
                code=403,
                msg="Forbidden",
                hdrs=None,  # type: ignore[arg-type]
                fp=io.BytesIO(
                    b'{"error":{"errors":[{"reason":"fileNotDownloadable"}]}}'
                ),
            )
        assert "/export?mimeType=text%2Fplain" in req.full_url
        return io.BytesIO(b"* TODO Exported from Docs\n")

    source = GoogleDriveSource(access_token="tok")
    with patch("urllib.request.urlopen", side_effect=fake_urlopen):
        text = source.read_org_file("doc-123")

    assert text == "* TODO Exported from Docs\n"
    assert len(calls) == 2
