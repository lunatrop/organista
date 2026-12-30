"""Storage sources for reading Org-mode files from iCloud Drive and Google Drive."""

from __future__ import annotations

import json
import os
import shutil
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Protocol

from organista.gdrive_auth import (
    GoogleAuthRequiredError,
    GoogleAuthStore,
    refresh_access_token,
)


@dataclass(frozen=True)
class OrgFileEntry:
    """Metadata for a discovered .org file or directory."""

    name: str
    identifier: str
    source: str
    modified_time: str | None = None
    is_folder: bool = False


@dataclass(frozen=True)
class DriveRootFolder:
    """A Google Drive directory selected as an Organista root."""

    folder_id: str
    name: str
    path: str = ""

    def to_dict(self) -> dict[str, str]:
        return {
            "folder_id": self.folder_id,
            "name": self.name,
            "path": self.path or self.name,
        }

    @classmethod
    def from_dict(cls, data: dict[str, object]) -> DriveRootFolder:
        folder_id = str(data.get("folder_id", "")).strip()
        name = str(data.get("name", "")).strip()
        if not folder_id or not name:
            raise ValueError("DriveRootFolder requires non-empty 'folder_id' and 'name'.")
        raw_path = str(data.get("path", "")).strip()
        return cls(folder_id=folder_id, name=name, path=raw_path or name)


class DriveRootStore:
    """Persists selected Google Drive root directories in drive_roots.json."""

    def __init__(self, config_dir: str | Path | None = None) -> None:
        if config_dir is not None:
            self.config_dir = Path(os.path.expanduser(str(config_dir)))
        else:
            self.config_dir = Path(os.path.expanduser("~/.organista"))

    @property
    def roots_file(self) -> Path:
        return self.config_dir / "drive_roots.json"

    def load_roots(self) -> list[DriveRootFolder]:
        if not self.roots_file.exists():
            return []
        try:
            payload = json.loads(self.roots_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return []
        if not isinstance(payload, dict):
            return []
        raw_roots = payload.get("roots")
        if not isinstance(raw_roots, list):
            return []
        roots: list[DriveRootFolder] = []
        for item in raw_roots:
            if isinstance(item, dict):
                try:
                    roots.append(DriveRootFolder.from_dict(item))
                except ValueError:
                    continue
        return roots

    def save_roots(self, roots: list[DriveRootFolder]) -> None:
        self.config_dir.mkdir(parents=True, exist_ok=True)
        payload = {"roots": [root.to_dict() for root in roots]}
        self.roots_file.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    def add_root(self, folder: DriveRootFolder) -> list[DriveRootFolder]:
        roots = self.load_roots()
        updated: list[DriveRootFolder] = []
        replaced = False
        for existing in roots:
            if existing.folder_id == folder.folder_id:
                updated.append(folder)
                replaced = True
            else:
                updated.append(existing)
        if not replaced:
            updated.append(folder)
        self.save_roots(updated)
        return updated

    def set_single_root(self, folder: DriveRootFolder) -> list[DriveRootFolder]:
        self.save_roots([folder])
        return [folder]

    def remove_root(self, folder_id: str) -> list[DriveRootFolder]:
        updated = [root for root in self.load_roots() if root.folder_id != folder_id]
        self.save_roots(updated)
        return updated

    def clear_roots(self) -> None:
        self.save_roots([])


class OrgSource(Protocol):
    """Interface for listing and reading .org files."""

    name: str

    def list_org_files(self) -> list[OrgFileEntry]:
        ...

    def read_org_file(self, identifier: str) -> str:
        ...


def default_icloud_paths() -> list[Path]:
    """Return common iOS / Pythonista iCloud Drive and Documents directories."""
    home = Path(os.path.expanduser("~"))
    return [
        home / "Library" / "Mobile Documents" / "com~apple~CloudDocs",
        home / "Documents",
    ]


class ICloudDriveSource:
    """Reads .org files from a local or iCloud Drive directory."""

    name = "iCloud Drive"

    def __init__(self, root_dir: str | Path | None = None) -> None:
        if root_dir is not None:
            self.root_dir = Path(os.path.expanduser(str(root_dir)))
        else:
            existing = next((p for p in default_icloud_paths() if p.exists()), None)
            self.root_dir = existing or Path(os.path.expanduser("~/Documents"))

    def list_org_files(self) -> list[OrgFileEntry]:
        if not self.root_dir.exists():
            return []
        entries: list[OrgFileEntry] = []
        for path in sorted(self.root_dir.rglob("*.org")):
            if any(part.startswith(".") for part in path.relative_to(self.root_dir).parts):
                continue
            entries.append(
                OrgFileEntry(
                    name=str(path.relative_to(self.root_dir)),
                    identifier=str(path),
                    source=self.name,
                )
            )
        return entries

    def read_org_file(self, identifier: str) -> str:
        path = Path(identifier)
        return path.read_text(encoding="utf-8", errors="replace").replace("\x00", "")


class PickedOrgFilesStore:
    """Local cache of .org files imported via the iOS Files document picker."""

    name = "Picked Files"
    SOURCE_LABEL = "Files (Google Drive)"

    def __init__(self, cache_dir: str | Path | None = None) -> None:
        if cache_dir is not None:
            self.cache_dir = Path(os.path.expanduser(str(cache_dir)))
        else:
            self.cache_dir = Path(os.path.expanduser("~/.organista/picked_org"))

    @staticmethod
    def _format_mtime(path: Path) -> str:
        return datetime.fromtimestamp(path.stat().st_mtime).strftime("%Y-%m-%d %H:%M")

    def import_file(self, src_path: str | Path) -> OrgFileEntry:
        """Copy a picked file into the local cache and return its OrgFileEntry."""
        src = Path(src_path)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        dest = self.cache_dir / src.name
        if src.resolve() != dest.resolve():
            shutil.copy2(src, dest)
        return OrgFileEntry(
            name=dest.name,
            identifier=str(dest),
            source=self.SOURCE_LABEL,
            modified_time=self._format_mtime(dest),
        )

    def list_org_files(self) -> list[OrgFileEntry]:
        """List cached imported files sorted newest first."""
        if not self.cache_dir.exists():
            return []
        files = [
            path
            for path in self.cache_dir.iterdir()
            if path.is_file() and not path.name.startswith(".")
        ]
        files.sort(key=lambda p: p.stat().st_mtime, reverse=True)
        return [
            OrgFileEntry(
                name=path.name,
                identifier=str(path),
                source=self.SOURCE_LABEL,
                modified_time=self._format_mtime(path),
            )
            for path in files
        ]

    def read_org_file(self, identifier: str) -> str:
        return Path(identifier).read_text(encoding="utf-8", errors="replace").replace("\x00", "")


class GoogleDriveSource:
    """Reads .org files from Google Drive via REST API v3 (stdlib only)."""

    name = "Google Drive"
    DRIVE_API_BASE = "https://www.googleapis.com/drive/v3/files"
    FOLDER_MIME_TYPE = "application/vnd.google-apps.folder"
    SHORTCUT_MIME_TYPE = "application/vnd.google-apps.shortcut"
    MY_DRIVE_ROOT_ID = "root"
    SHARED_WITH_ME_ID = "__shared_with_me__"

    def __init__(
        self,
        access_token: str | None = None,
        folder_id: str | None = None,
        timeout: float = 15.0,
        auth_store: GoogleAuthStore | None = None,
    ) -> None:
        self._explicit_token = access_token
        self.folder_id = folder_id
        self.timeout = timeout
        self.auth_store = auth_store or GoogleAuthStore()

    @staticmethod
    def _escape_query_value(value: str) -> str:
        return value.replace("\\", "\\\\").replace("'", "\\'")

    @property
    def is_authenticated(self) -> bool:
        """Return True if an explicit, env, or stored OAuth token is present."""
        return bool(
            self._explicit_token
            or os.environ.get("ORGANISTA_GDRIVE_TOKEN")
            or self.auth_store.load_tokens() is not None
        )

    def _get_access_token(self, force_refresh: bool = False) -> str:
        if self._explicit_token:
            if force_refresh:
                raise GoogleAuthRequiredError("Access token expired or invalid.")
            return self._explicit_token

        env_token = os.environ.get("ORGANISTA_GDRIVE_TOKEN")
        if env_token:
            if force_refresh:
                raise GoogleAuthRequiredError("Access token expired or invalid.")
            return env_token

        tokens = self.auth_store.load_tokens()
        if tokens is None:
            raise GoogleAuthRequiredError(
                "Not signed in to Google Drive. Tap 'Google Sign-In' or use 'Pick .org File'."
            )

        if force_refresh or tokens.is_expired():
            if not tokens.refresh_token:
                if force_refresh:
                    raise GoogleAuthRequiredError(
                        "Google Drive session expired. Please sign in again."
                    )
                return tokens.access_token

            client_config = self.auth_store.load_client_config()
            if not client_config:
                if force_refresh:
                    raise GoogleAuthRequiredError(
                        "Google Drive token expired and no OAuth client config is saved "
                        "to refresh it."
                    )
                return tokens.access_token

            refreshed = refresh_access_token(
                client_config,
                tokens.refresh_token,
                timeout=self.timeout,
            )
            self.auth_store.save_tokens(refreshed)
            return refreshed.access_token

        return tokens.access_token

    def _fetch_with_token(self, url: str, token: str) -> bytes:
        req = urllib.request.Request(
            url,
            headers={"Authorization": f"Bearer {token}"},
        )
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            return resp.read()

    def _request(self, url: str) -> bytes:
        token = self._get_access_token(force_refresh=False)
        try:
            return self._fetch_with_token(url, token)
        except urllib.error.HTTPError as exc:
            if exc.code == 401 and self._explicit_token is None:
                new_token = self._get_access_token(force_refresh=True)
                try:
                    return self._fetch_with_token(url, new_token)
                except urllib.error.HTTPError as retry_exc:
                    detail = retry_exc.read().decode("utf-8", errors="replace")
                    raise RuntimeError(
                        f"Google Drive API error {retry_exc.code}: {detail}"
                    ) from retry_exc
            detail = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"Google Drive API error {exc.code}: {detail}") from exc

    def _list_files_paginated(
        self,
        query: str,
        fields: str = "files(id,name,mimeType,fileExtension,modifiedTime,shortcutDetails)",
        max_pages: int = 5,
        page_size: int = 1000,
    ) -> list[dict[str, object]]:
        items: list[dict[str, object]] = []
        page_token: str | None = None
        for _ in range(max_pages):
            param_map = {
                "q": query,
                "fields": f"nextPageToken,{fields}",
                "pageSize": str(page_size),
                "supportsAllDrives": "true",
                "includeItemsFromAllDrives": "true",
            }
            if page_token:
                param_map["pageToken"] = page_token
            params = urllib.parse.urlencode(param_map)
            payload = json.loads(self._request(f"{self.DRIVE_API_BASE}?{params}").decode("utf-8"))
            batch = payload.get("files", [])
            if isinstance(batch, list):
                items.extend(item for item in batch if isinstance(item, dict))
            next_token = payload.get("nextPageToken")
            if not next_token:
                break
            page_token = str(next_token)
        return items

    @staticmethod
    def _is_org_filename(name: str, file_ext: str = "") -> bool:
        return (
            name.lower().endswith((".org", ".org_archive", ".org.txt"))
            or file_ext.lower() == "org"
        )

    def _resolve_drive_item(
        self, item: dict[str, object]
    ) -> tuple[str, str, str, str, str | None] | None:
        item_id = item.get("id")
        name = item.get("name")
        mime = str(item.get("mimeType", ""))
        file_ext = str(item.get("fileExtension", ""))
        mtime_raw = item.get("modifiedTime")
        if mime == self.SHORTCUT_MIME_TYPE:
            shortcut = item.get("shortcutDetails")
            if isinstance(shortcut, dict) and shortcut.get("targetId"):
                item_id = shortcut["targetId"]
                mime = str(shortcut.get("targetMimeType", ""))
        if not item_id or not name:
            return None
        mtime = str(mtime_raw) if mtime_raw else None
        return (str(item_id), str(name), mime, file_ext, mtime)

    def list_subfolders(self, parent_id: str = "root") -> list[OrgFileEntry]:
        """List direct subfolders (and folder shortcuts) inside parent_id."""
        if parent_id == self.SHARED_WITH_ME_ID:
            query = f"trashed = false and sharedWithMe = true and mimeType = '{self.FOLDER_MIME_TYPE}'"
        else:
            escaped = self._escape_query_value(parent_id)
            query = (
                f"trashed = false and '{escaped}' in parents "
                f"and (mimeType = '{self.FOLDER_MIME_TYPE}' "
                f"or mimeType = '{self.SHORTCUT_MIME_TYPE}')"
            )
        raw_items = self._list_files_paginated(query)
        folders: list[OrgFileEntry] = []
        for item in raw_items:
            resolved = self._resolve_drive_item(item)
            if resolved is None:
                continue
            item_id, name, mime, _file_ext, mtime = resolved
            if mime == self.FOLDER_MIME_TYPE:
                folders.append(
                    OrgFileEntry(
                        name=name,
                        identifier=item_id,
                        source=self.name,
                        modified_time=mtime,
                        is_folder=True,
                    )
                )
        folders.sort(key=lambda entry: entry.name.lower())
        return folders

    def inspect_directory(
        self,
        folder_id: str = "root",
        include_non_org: bool = False,
    ) -> tuple[list[OrgFileEntry], int]:
        """List matching files (first) and subfolders inside folder_id, plus skipped count."""
        if folder_id == self.SHARED_WITH_ME_ID:
            query = "trashed = false and sharedWithMe = true"
        else:
            escaped = self._escape_query_value(folder_id)
            query = f"trashed = false and '{escaped}' in parents"
        raw_items = self._list_files_paginated(query)
        org_files: list[OrgFileEntry] = []
        folders: list[OrgFileEntry] = []
        skipped_files = 0
        for item in raw_items:
            resolved = self._resolve_drive_item(item)
            if resolved is None:
                continue
            item_id, name, mime, file_ext, mtime = resolved
            if mime == self.FOLDER_MIME_TYPE:
                folders.append(
                    OrgFileEntry(
                        name=name,
                        identifier=item_id,
                        source=self.name,
                        modified_time=mtime,
                        is_folder=True,
                    )
                )
            elif include_non_org or self._is_org_filename(name, file_ext):
                org_files.append(
                    OrgFileEntry(
                        name=name,
                        identifier=item_id,
                        source=self.name,
                        modified_time=mtime,
                        is_folder=False,
                    )
                )
            else:
                skipped_files += 1
        org_files.sort(key=lambda entry: entry.name.lower())
        folders.sort(key=lambda entry: entry.name.lower())
        return org_files + folders, skipped_files

    def list_directory_contents(
        self,
        folder_id: str = "root",
        include_non_org: bool = False,
    ) -> list[OrgFileEntry]:
        """List .org files (first) and subfolders inside folder_id."""
        entries, _skipped = self.inspect_directory(
            folder_id=folder_id,
            include_non_org=include_non_org,
        )
        return entries

    def list_org_files(self) -> list[OrgFileEntry]:
        q_parts = ["trashed = false", "name contains '.org'"]
        if self.folder_id:
            q_parts.append(f"'{self.folder_id}' in parents")
        params = urllib.parse.urlencode(
            {
                "q": " and ".join(q_parts),
                "fields": "files(id,name,modifiedTime)",
                "orderBy": "modifiedTime desc",
                "pageSize": "100",
            }
        )
        payload = json.loads(self._request(f"{self.DRIVE_API_BASE}?{params}").decode("utf-8"))
        files = payload.get("files", [])
        return [
            OrgFileEntry(
                name=item["name"],
                identifier=item["id"],
                source=self.name,
                modified_time=item.get("modifiedTime"),
            )
            for item in files
            if item.get("name", "").endswith(".org")
        ]

    def read_org_file(self, identifier: str) -> str:
        encoded_id = urllib.parse.quote(identifier)
        url = f"{self.DRIVE_API_BASE}/{encoded_id}?alt=media&supportsAllDrives=true"
        try:
            return self._request(url).decode("utf-8", errors="replace").replace("\x00", "")
        except RuntimeError as exc:
            if "fileNotDownloadable" in str(exc):
                export_url = f"{self.DRIVE_API_BASE}/{encoded_id}/export?mimeType=text%2Fplain"
                return self._request(export_url).decode("utf-8", errors="replace").replace("\x00", "")
            raise
