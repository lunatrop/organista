"""Smoke tests for the Pythonista UI using the local ui stub."""

from __future__ import annotations

import sys
from pathlib import Path

# Ensure tests/stubs is on sys.path so `import ui` resolves on Linux.
STUBS_DIR = str(Path(__file__).resolve().parent / "stubs")
if STUBS_DIR not in sys.path:
    sys.path.insert(0, STUBS_DIR)

from organista.app import OrganistaView  # noqa: E402
from organista.sources import GoogleDriveSource, ICloudDriveSource  # noqa: E402


def test_organista_view_selects_and_renders_org_file(tmp_path: Path) -> None:
    (tmp_path / "demo.org").write_text("#+TITLE: Demo\n* TODO Test UI :ios:\nBody\n", encoding="utf-8")
    view = OrganistaView(
        icloud_source=ICloudDriveSource(root_dir=tmp_path),
        gdrive_source=GoogleDriveSource(access_token="dummy"),
    )

    assert len(view.entries) == 1
    assert view.tableview_number_of_rows(view.table, 0) == 1

    cell = view.tableview_cell_for_row(view.table, 0, 0)
    assert cell.text_label.text == "demo.org"

    view.tableview_did_select(view.table, 0, 0)
    assert "# Demo" in view.detail_text.text
    assert "[TODO] Test UI" in view.detail_text.text
