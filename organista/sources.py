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
    """Metadata for a discovered .org file."""

    name: str
    identifier: str
    source: str
    modified_time: str | None = None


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
        return path.read_text(encoding="utf-8")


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
        return Path(identifier).read_text(encoding="utf-8")


class GoogleDriveSource:
    """Reads .org files from Google Drive via REST API v3 (stdlib only)."""

    name = "Google Drive"
    DRIVE_API_BASE = "https://www.googleapis.com/drive/v3/files"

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
        url = f"{self.DRIVE_API_BASE}/{urllib.parse.quote(identifier)}?alt=media"
        return self._request(url).decode("utf-8")
