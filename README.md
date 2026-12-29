# Organista

A lightweight **Pythonista (iOS)** app to browse and read Org-mode (`.org`) files from **iCloud Drive** and **Google Drive**, using only the Python standard library and Pythonista's built-in `ui` module.

## Project Structure

```text
organista/
├── main.py                  # Entry point for Pythonista (tap Run)
├── organista/
│   ├── __init__.py
│   ├── org_parser.py        # Pure-Python Org-mode parser (headings, TODOs, tags, metadata)
│   ├── sources.py           # iCloud Drive & Google Drive (REST API + Files) readers
│   └── app.py               # Pythonista iOS UI (TableView + detail viewer)
└── tests/
    ├── stubs/ui.py          # Lightweight Pythonista `ui` stub for remote testing
    ├── test_org_parser.py
    ├── test_sources.py
    └── test_app_smoke.py
```

## Setup on iPhone (Working Copy + Pythonista)

1. Open **Working Copy** on your iPhone and clone `lunatrop/organista`.
2. Open **Pythonista** → **External Files** → **Open…** → choose **Working Copy** → select the `organista` folder.
3. Open `main.py` and tap **Run**.

## Reading Org-mode Files

- **iCloud Drive:** Points to a local/iCloud folder (defaults to Pythonista's `~/Documents`, or pass/pick your iCloud Drive folder via **External Files**).
- **Google Drive:**
  - **REST API mode:** Uses Python's `urllib.request` with a Google Drive OAuth2 access token (can be stored in Pythonista's `keychain` under service `"organista_gdrive"` or set via `ORGANISTA_GDRIVE_TOKEN`).
  - **Files mode:** Can also read `.org` files from any synced folder opened via iOS Files.

## Running Tests (Remote / Local)

```bash
pytest
```
