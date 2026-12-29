"""Storage sources for reading Org-mode files from iCloud Drive and Google Drive."""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol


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


class GoogleDriveSource:
    """Reads .org files from Google Drive via REST API v3 (stdlib only)."""

    name = "Google Drive"
    DRIVE_API_BASE = "https://www.googleapis.com/drive/v3/files"

    def __init__(
        self,
        access_token: str | None = None,
        folder_id: str | None = None,
        timeout: float = 15.0,
    ) -> None:
        self.access_token = access_token or self._load_token()
        self.folder_id = folder_id
        self.timeout = timeout

    @staticmethod
    def _load_token() -> str | None:
        env_token = os.environ.get("ORGANISTA_GDRIVE_TOKEN")
        if env_token:
            return env_token
        try:
            import keychain  # type: ignore[import-not-found]

            return keychain.get_password("organista_gdrive", "oauth_token")
        except ImportError:
            return None

    def _request(self, url: str) -> bytes:
        if not self.access_token:
            raise RuntimeError(
                "Missing Google Drive OAuth2 access token. "
                "Set ORGANISTA_GDRIVE_TOKEN or save it in Pythonista keychain "
                "under ('organista_gdrive', 'oauth_token')."
            )
        req = urllib.request.Request(
            url,
            headers={"Authorization": f"Bearer {self.access_token}"},
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                return resp.read()
        except urllib.error.HTTPError as exc:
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
