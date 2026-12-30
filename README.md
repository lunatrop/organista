# Organista

A lightweight **Pythonista (iOS)** app to browse and read Org-mode (`.org`) files from **Google Drive**, using only the Python standard library and Pythonista's built-in `ui`, `dialogs`, `keychain`, and `objc_util` modules.

> iCloud Drive is temporarily disabled in the UI while focusing on Google Drive (`ICloudDriveSource` remains available in `organista/sources.py`).

## Project Structure

```text
organista/
├── main.py                  # Entry point for Pythonista (tap Run)
├── organista/
│   ├── __init__.py
│   ├── gdrive_auth.py       # OAuth 2.0 PKCE loopback flow, token refresh, keychain/file store
│   ├── org_parser.py        # Pure-Python Org-mode parser (headings, TODOs, tags, metadata)
│   ├── org_latex.py         # Offline Org-LaTeX parser and LaTeX-to-MathML Core compiler
│   ├── org_format.py        # HTML formatter, Orgzly-style search engine, viewport prefs
│   ├── viewport.py          # WebView-backed Org reader with search bar & word-wrap toggle
│   ├── sources.py           # Google Drive REST API v3, picked Files cache, and iCloud source
│   └── app.py               # Pythonista iOS UI (Google Sign-In, Pick .org File, viewer)
└── tests/
    ├── stubs/ui.py          # Lightweight Pythonista `ui` stub for remote testing
    ├── test_gdrive_auth.py
    ├── test_org_parser.py
    ├── test_org_latex.py
    ├── test_org_format.py
    ├── test_sources.py
    └── test_app_smoke.py
```

## Setup on iPhone (Working Copy + Pythonista)

1. Open **Working Copy** on your iPhone and clone `lunatrop/organista` (or pull latest changes).
2. Open **Pythonista** → **External Files** → **Open…** → choose **Working Copy** → select the `organista` folder.
3. Open `main.py` and tap **Run**.

## Connecting Google Drive

### Option 1 — Quick Start with iOS Files Picker (Zero OAuth Setup)

1. Make sure the **Google Drive** app is installed and enabled in the iOS **Files** app.
2. In Organista, tap **Pick .org File**.
3. Browse to **Google Drive** and pick any `.org` file. It is cached locally under `~/.organista/picked_org/` and opens immediately.

### Option 2 — Full Google Drive Sync (OAuth 2.0 Desktop Client)

Organista supports the OAuth 2.0 Authorization Code + PKCE (`S256`) flow directly in Pythonista using an in-app `SFSafariViewController` (with an external Safari + URL-paste fallback):

1. Open **Google Cloud Console** and create or select a project.
2. Go to **APIs & Services → Library** and enable **Google Drive API**.
3. Go to **Google Auth Platform / OAuth consent screen**:
   - Choose **External** user type and keep publishing status in **Testing**.
   - Add your Gmail address under **Test users**.
4. Go to **APIs & Services → Credentials → Create Credentials → OAuth client ID**:
   - Application type: **Desktop app**.
   - Download the JSON file (`credentials.json`) to your iPhone (Files or Google Drive).
5. In Organista, tap **Google Sign-In** → **Import credentials.json from Files**.
6. Complete sign-in in the in-app Safari sheet. Tokens (including the refresh token) are saved in Pythonista's `keychain` under service `"organista_gdrive"` and auto-refresh on expiry.

### Selecting Root Directories & Browsing Folders

Once signed in to Google Drive:
- Tap **Roots** in the top toolbar to browse your Google Drive folders (including **Shared with me** and folder shortcuts).
- Tap **+ Add This Folder** to pin one or more root directories, or **Use Only This** to open directly inside a single folder.
- Tap **Done** to save; selections persist in `~/.organista/drive_roots.json`. Use **Clear all (Use My Drive)** inside the picker to reset to `My Drive`.
- Tap any folder row (`📁 name/`) to browse its subdirectories and `.org` files, and tap **`⬅️ ..`** to move back up.

### Org-Mode Viewport, Search & Word Wrap

Opening a `.org` file loads it into a formatted `ui.WebView` viewport inspired by Orgzly, Organice, and MobileOrg:
- **Formatting:** collapsible outline levels, color-coded TODO/DONE/CANCELED badges, priorities (`[#A]`–`[#C]`), tags, `SCHEDULED`/`DEADLINE` (with overdue highlights)/`CLOSED` chips, folded `:PROPERTIES:`/`:LOGBOOK:` drawers, Org tables, checklists (`[ ]`/`[X]`/`[-]`), source/quote blocks, links, timestamps, statistics cookies, and boundary-aware inline markup (`*bold*`, `/italic/`, `_underline_`, `+strike+`, `~code~`, `=verbatim=`).
- **Math (`org-latex`):** offline, zero-CDN LaTeX-to-MathML Core rendering natively displayed by iOS WebKit for `$...$`, `\(...\)`, `\[...\]`, `$$...$$`, `@@latex:...@@`, `#+BEGIN_EXPORT latex` / `#+BEGIN_LATEX`, math environments (`equation`, `align`, `gather`, `multline`, `pmatrix`/`bmatrix`/`vmatrix`, `cases`, `array`), and Org entities (`\alpha`, `\Rightarrow`, `\infty`, `\dollar`). Also renders `#+ATTR_LaTeX:` / `#+CAPTION:` / `#+LATEX:` directives (including `:mode math` / `inline-math` and chained math tables, table `:align`/`:booktabs`/`:width`/`:fontsize`/`:center`, theorem/proof `:options`, inline/styled lists, and horizontal rules). Respects `#+OPTIONS: tex:nil` and `#+OPTIONS: tex:verbatim`.
- **Search (`🔍 Search`):** live full-text match highlighting with **`▲`/`▼`** prev/next navigation, plus Orgzly-style structured queries (`i.todo`, `.it.done`, `t.work` with inheritance, `tn.work`, `p.a`, `s.today`, `d.overdue`, `OR`, quoted phrases, and `-`/`.` negation). Tap **`Filter`/`All`** to switch between the full outline and matched headings with ancestor breadcrumbs.
- **Controls:** **`Wrap: ON`/`Wrap: OFF`** toggles soft word wrap vs horizontal scrolling (persisted in `~/.organista/viewport_prefs.json`), **`Fold`/`Unfold`** collapses or expands all headings, and **`⤢ Full`/`⤡ Split`** toggles full-height reading mode.

> **Security note:** `credentials.json`, `gdrive_credentials.json`, `client_secret*.json`, and `.organista/` are listed in `.gitignore` so secrets are never accidentally committed.

## Running Tests (Remote / Local)

```bash
python3 -m pytest -v
```
