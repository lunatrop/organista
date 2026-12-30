"""Google Drive OAuth 2.0 (PKCE) helper for Pythonista and desktop Python."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Callable

GOOGLE_AUTH_ENDPOINT = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_ENDPOINT = "https://oauth2.googleapis.com/token"
DRIVE_READONLY_SCOPE = "https://www.googleapis.com/auth/drive.readonly"
KEYCHAIN_SERVICE = "organista_gdrive"
_KEYCHAIN_CLIENT_CONFIG = "client_config_json"
_KEYCHAIN_TOKEN_SET = "token_set_json"
_KEYCHAIN_LEGACY_TOKEN = "oauth_token"


class GoogleOAuthError(RuntimeError):
    """Raised when a Google OAuth 2.0 operation fails."""


class GoogleAuthRequiredError(GoogleOAuthError):
    """Raised when Google Drive requires interactive user sign-in."""


@dataclass(frozen=True)
class OAuthClientConfig:
    """Google Cloud OAuth 2.0 Client credentials (Desktop app recommended)."""

    client_id: str
    client_secret: str | None = None

    @classmethod
    def from_json_text(cls, raw: str) -> OAuthClientConfig:
        """Parse credentials from Google Cloud JSON (`installed`, `web`, or flat)."""
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ValueError(f"Invalid OAuth credentials JSON: {exc}") from exc
        if not isinstance(data, dict):
            raise ValueError("OAuth credentials JSON must be an object.")
        return cls.from_dict(data)

    @classmethod
    def from_dict(cls, data: dict[str, object]) -> OAuthClientConfig:
        """Build config from a Google Cloud client dict or flat dict."""
        if "installed" in data and isinstance(data["installed"], dict):
            inner = data["installed"]
        elif "web" in data and isinstance(data["web"], dict):
            inner = data["web"]
        else:
            inner = data

        raw_id = inner.get("client_id")
        if not isinstance(raw_id, str) or not raw_id.strip():
            raise ValueError("OAuth credentials JSON is missing a non-empty 'client_id'.")

        raw_secret = inner.get("client_secret")
        secret = raw_secret.strip() if isinstance(raw_secret, str) and raw_secret.strip() else None
        return cls(client_id=raw_id.strip(), client_secret=secret)

    def to_dict(self) -> dict[str, str]:
        """Serialize client config to a JSON-compatible dictionary."""
        result = {"client_id": self.client_id}
        if self.client_secret:
            result["client_secret"] = self.client_secret
        return result


@dataclass(frozen=True)
class OAuthTokenSet:
    """OAuth 2.0 access token and optional refresh metadata."""

    access_token: str
    refresh_token: str | None = None
    expires_at: float | None = None
    token_type: str = "Bearer"

    def is_expired(self, skew_seconds: float = 60.0) -> bool:
        """Return True when the access token is expired or within skew_seconds."""
        return self.expires_at is not None and time.time() >= (self.expires_at - skew_seconds)

    def to_dict(self) -> dict[str, object]:
        """Serialize token set to a JSON-compatible dictionary."""
        return {
            "access_token": self.access_token,
            "refresh_token": self.refresh_token,
            "expires_at": self.expires_at,
            "token_type": self.token_type,
        }

    @classmethod
    def from_dict(cls, data: dict[str, object]) -> OAuthTokenSet:
        """Build token set from a serialized dictionary."""
        access_token = data.get("access_token")
        if not isinstance(access_token, str) or not access_token:
            raise ValueError("Token payload is missing 'access_token'.")
        refresh_token = data.get("refresh_token")
        if not isinstance(refresh_token, str) or not refresh_token:
            refresh_token = None
        expires_raw = data.get("expires_at")
        expires_at = float(expires_raw) if isinstance(expires_raw, (int, float)) else None
        token_type = data.get("token_type")
        if not isinstance(token_type, str) or not token_type:
            token_type = "Bearer"
        return cls(
            access_token=access_token,
            refresh_token=refresh_token,
            expires_at=expires_at,
            token_type=token_type,
        )


def _load_keychain_module():
    try:
        import keychain  # type: ignore[import-not-found]

        return keychain
    except ImportError:
        return None


class GoogleAuthStore:
    """Stores Google OAuth client config and tokens in Pythonista keychain or JSON file."""

    def __init__(self, config_dir: str | Path | None = None, use_keychain: bool = True) -> None:
        self.config_dir = (
            Path(os.path.expanduser(str(config_dir)))
            if config_dir is not None
            else Path(os.path.expanduser("~/.organista"))
        )
        self._keychain = _load_keychain_module() if use_keychain else None

    @property
    def auth_file(self) -> Path:
        return self.config_dir / "auth.json"

    def _read_auth_file(self) -> dict[str, object]:
        if not self.auth_file.exists():
            return {}
        try:
            data = json.loads(self.auth_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}
        return data if isinstance(data, dict) else {}

    def _write_auth_file(self, data: dict[str, object]) -> None:
        self.config_dir.mkdir(parents=True, exist_ok=True)
        self.auth_file.write_text(json.dumps(data, indent=2), encoding="utf-8")
        try:
            os.chmod(self.auth_file, 0o600)
        except OSError:
            pass

    def _candidate_credential_files(self) -> list[Path]:
        names = ("credentials.json", "gdrive_credentials.json")
        dirs = [
            self.config_dir,
            Path.cwd(),
            Path(__file__).resolve().parent.parent,
        ]
        paths: list[Path] = []
        seen: set[Path] = set()
        for directory in dirs:
            for name in names:
                candidate = directory / name
                if candidate not in seen:
                    seen.add(candidate)
                    paths.append(candidate)
        return paths

    def load_client_config(self) -> OAuthClientConfig | None:
        """Load OAuth client config from keychain, auth.json, or discovered credentials JSON."""
        if self._keychain is not None:
            try:
                raw = self._keychain.get_password(KEYCHAIN_SERVICE, _KEYCHAIN_CLIENT_CONFIG)
            except Exception:
                raw = None
            if raw:
                try:
                    return OAuthClientConfig.from_json_text(raw)
                except ValueError:
                    pass

        file_data = self._read_auth_file()
        client_data = file_data.get("client_config")
        if isinstance(client_data, dict):
            try:
                return OAuthClientConfig.from_dict(client_data)
            except ValueError:
                pass

        for candidate in self._candidate_credential_files():
            if not candidate.is_file():
                continue
            try:
                return OAuthClientConfig.from_json_text(candidate.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue

        return None

    def save_client_config(self, config: OAuthClientConfig) -> None:
        """Persist OAuth client config to keychain if available, else auth.json."""
        if self._keychain is not None:
            self._keychain.set_password(
                KEYCHAIN_SERVICE,
                _KEYCHAIN_CLIENT_CONFIG,
                json.dumps(config.to_dict()),
            )
            return
        file_data = self._read_auth_file()
        file_data["client_config"] = config.to_dict()
        self._write_auth_file(file_data)

    def load_tokens(self) -> OAuthTokenSet | None:
        """Load OAuth tokens from keychain (including legacy token) or auth.json."""
        if self._keychain is not None:
            try:
                raw = self._keychain.get_password(KEYCHAIN_SERVICE, _KEYCHAIN_TOKEN_SET)
            except Exception:
                raw = None
            if raw:
                try:
                    data = json.loads(raw)
                    if isinstance(data, dict):
                        return OAuthTokenSet.from_dict(data)
                except (json.JSONDecodeError, ValueError):
                    pass

            try:
                legacy = self._keychain.get_password(KEYCHAIN_SERVICE, _KEYCHAIN_LEGACY_TOKEN)
            except Exception:
                legacy = None
            if legacy:
                return OAuthTokenSet(access_token=legacy)

        file_data = self._read_auth_file()
        token_data = file_data.get("tokens")
        if isinstance(token_data, dict):
            try:
                return OAuthTokenSet.from_dict(token_data)
            except ValueError:
                pass
        return None

    def save_tokens(self, tokens: OAuthTokenSet) -> None:
        """Persist OAuth tokens to keychain if available, else auth.json."""
        if self._keychain is not None:
            self._keychain.set_password(
                KEYCHAIN_SERVICE,
                _KEYCHAIN_TOKEN_SET,
                json.dumps(tokens.to_dict()),
            )
            self._keychain.set_password(
                KEYCHAIN_SERVICE,
                _KEYCHAIN_LEGACY_TOKEN,
                tokens.access_token,
            )
            return
        file_data = self._read_auth_file()
        file_data["tokens"] = tokens.to_dict()
        self._write_auth_file(file_data)

    def clear_tokens(self) -> None:
        """Delete stored OAuth tokens from keychain and auth.json."""
        if self._keychain is not None:
            for account in (_KEYCHAIN_TOKEN_SET, _KEYCHAIN_LEGACY_TOKEN):
                try:
                    self._keychain.delete_password(KEYCHAIN_SERVICE, account)
                except Exception:
                    pass
        if self.auth_file.exists():
            file_data = self._read_auth_file()
            if "tokens" in file_data:
                file_data.pop("tokens", None)
                self._write_auth_file(file_data)


def generate_pkce_pair() -> tuple[str, str]:
    """Generate a PKCE (code_verifier, S256 code_challenge) pair."""
    verifier = secrets.token_urlsafe(48)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return verifier, challenge


def build_authorization_url(
    client_id: str,
    redirect_uri: str,
    state: str,
    code_challenge: str,
    scope: str = DRIVE_READONLY_SCOPE,
) -> str:
    """Build the Google OAuth 2.0 authorization URL."""
    params = urllib.parse.urlencode(
        {
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": scope,
            "state": state,
            "code_challenge": code_challenge,
            "code_challenge_method": "S256",
            "access_type": "offline",
            "prompt": "consent",
        }
    )
    return f"{GOOGLE_AUTH_ENDPOINT}?{params}"


def extract_code_from_callback_url(
    callback_url: str,
    expected_state: str | None = None,
) -> str:
    """Extract the authorization code from a callback URL, relative path, or raw code."""
    cleaned = callback_url.strip()
    if not cleaned:
        raise GoogleOAuthError("No authorization code found in redirect URL.")

    if "://" not in cleaned and "?" not in cleaned:
        return cleaned

    parsed = urllib.parse.urlsplit(cleaned)
    query = urllib.parse.parse_qs(parsed.query)

    error = query.get("error", [None])[0]
    if error:
        description = query.get("error_description", [None])[0]
        if description:
            raise GoogleOAuthError(f"Google OAuth error: {error} ({description})")
        raise GoogleOAuthError(f"Google OAuth error: {error}")

    if expected_state is not None:
        state = query.get("state", [None])[0]
        if state != expected_state:
            raise GoogleOAuthError("OAuth state mismatch.")

    code = query.get("code", [None])[0]
    if not code:
        raise GoogleOAuthError("No authorization code found in redirect URL.")
    return code


def _post_token_request(
    payload: dict[str, str],
    action_label: str,
    timeout: float = 15.0,
) -> dict[str, object]:
    body = urllib.parse.urlencode(payload).encode("utf-8")
    req = urllib.request.Request(
        GOOGLE_TOKEN_ENDPOINT,
        data=body,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
    except urllib.error.HTTPError as exc:
        raw_detail = exc.read().decode("utf-8", errors="replace")
        detail = raw_detail
        try:
            err_json = json.loads(raw_detail)
            if isinstance(err_json, dict):
                err = err_json.get("error")
                desc = err_json.get("error_description")
                if err and desc:
                    detail = f"{err}: {desc}"
                elif err:
                    detail = str(err)
        except json.JSONDecodeError:
            pass
        raise GoogleOAuthError(f"{action_label} ({exc.code}): {detail}") from exc
    except urllib.error.URLError as exc:
        raise GoogleOAuthError(f"{action_label}: {exc.reason}") from exc

    try:
        data = json.loads(raw.decode("utf-8"))
    except json.JSONDecodeError as exc:
        raise GoogleOAuthError(f"{action_label}: invalid JSON response") from exc
    if not isinstance(data, dict) or not data.get("access_token"):
        raise GoogleOAuthError(f"{action_label}: response missing access_token")
    return data


def _token_set_from_response(
    data: dict[str, object],
    fallback_refresh_token: str | None = None,
) -> OAuthTokenSet:
    expires_at: float | None = None
    expires_in = data.get("expires_in")
    if isinstance(expires_in, (int, float)):
        expires_at = time.time() + float(expires_in)

    refresh_token = data.get("refresh_token")
    if not isinstance(refresh_token, str) or not refresh_token:
        refresh_token = fallback_refresh_token

    token_type = data.get("token_type")
    if not isinstance(token_type, str) or not token_type:
        token_type = "Bearer"

    return OAuthTokenSet(
        access_token=str(data["access_token"]),
        refresh_token=refresh_token,
        expires_at=expires_at,
        token_type=token_type,
    )


def exchange_code_for_tokens(
    config: OAuthClientConfig,
    code: str,
    redirect_uri: str,
    code_verifier: str,
    timeout: float = 15.0,
) -> OAuthTokenSet:
    """Exchange an authorization code and PKCE verifier for OAuth tokens."""
    payload = {
        "client_id": config.client_id,
        "code": code,
        "code_verifier": code_verifier,
        "grant_type": "authorization_code",
        "redirect_uri": redirect_uri,
    }
    if config.client_secret:
        payload["client_secret"] = config.client_secret
    data = _post_token_request(payload, "Token exchange failed", timeout=timeout)
    return _token_set_from_response(data)


def refresh_access_token(
    config: OAuthClientConfig,
    refresh_token: str,
    timeout: float = 15.0,
) -> OAuthTokenSet:
    """Use a refresh token to obtain a fresh Google OAuth access token."""
    payload = {
        "client_id": config.client_id,
        "refresh_token": refresh_token,
        "grant_type": "refresh_token",
    }
    if config.client_secret:
        payload["client_secret"] = config.client_secret
    data = _post_token_request(payload, "Token refresh failed", timeout=timeout)
    return _token_set_from_response(data, fallback_refresh_token=refresh_token)


def _present_safari_vc(
    auth_url: str,
    host_view: object | None = None,
) -> tuple[Callable[[], None], Callable[[], bool]] | None:
    """Present SFSafariViewController inside Pythonista via objc_util if available."""
    try:
        import objc_util  # type: ignore[import-not-found]
    except ImportError:
        return None

    try:
        ns_bundle = objc_util.ObjCClass("NSBundle")
        safari_bundle = ns_bundle.bundleWithPath_(
            "/System/Library/Frameworks/SafariServices.framework"
        )
        if safari_bundle is not None and not safari_bundle.isLoaded():
            safari_bundle.load()

        safari_vc_cls = objc_util.ObjCClass("SFSafariViewController")
        nsurl_cls = objc_util.ObjCClass("NSURL")
        ui_app_cls = objc_util.ObjCClass("UIApplication")
    except Exception:
        return None

    holder: dict[str, object] = {"vc": None, "presented": False}

    @objc_util.on_main_thread
    def _show() -> None:
        root_vc = None
        if host_view is not None:
            try:
                objc_host = objc_util.ObjCInstance(host_view)
                window = objc_host.window()
                if window is not None:
                    root_vc = window.rootViewController()
            except Exception:
                root_vc = None

        if root_vc is None:
            app = ui_app_cls.sharedApplication()
            key_window = app.keyWindow()
            if key_window is not None:
                root_vc = key_window.rootViewController()
            if root_vc is None:
                windows = app.windows()
                if windows is not None:
                    for idx in range(int(windows.count())):
                        win = windows.objectAtIndex_(idx)
                        if win is not None and win.rootViewController() is not None:
                            root_vc = win.rootViewController()
                            break

        if root_vc is None:
            return

        top_vc = root_vc
        while top_vc.presentedViewController() is not None:
            top_vc = top_vc.presentedViewController()

        url = nsurl_cls.URLWithString_(auth_url)
        safari_vc = safari_vc_cls.alloc().initWithURL_(url)
        top_vc.presentViewController_animated_completion_(safari_vc, True, None)
        holder["vc"] = safari_vc
        holder["presented"] = True

    try:
        _show()
    except Exception:
        return None

    if not holder["presented"] or holder["vc"] is None:
        return None

    @objc_util.on_main_thread
    def _dismiss() -> None:
        vc = holder.get("vc")
        if vc is not None and vc.presentingViewController() is not None:
            vc.dismissViewControllerAnimated_completion_(True, None)

    def _is_dismissed() -> bool:
        vc = holder.get("vc")
        if vc is None:
            return True
        try:
            return vc.presentingViewController() is None
        except Exception:
            return False

    return _dismiss, _is_dismissed


class _OAuthCallbackServer(HTTPServer):
    callback_path: str | None = None


class _OAuthCallbackHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802
        if self.path.startswith("/favicon.ico"):
            self.send_response(204)
            self.end_headers()
            return

        server: _OAuthCallbackServer = self.server  # type: ignore[assignment]
        server.callback_path = self.path
        html = (
            b"<!doctype html><html><body style='font-family:-apple-system,sans-serif;"
            b"padding:24px;'><h3>Organista connected to Google Drive</h3>"
            b"<p>You can return to Pythonista.</p></body></html>"
        )
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(html)))
        self.end_headers()
        self.wfile.write(html)

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        return


def run_loopback_oauth_flow(
    config: OAuthClientConfig,
    auth_store: GoogleAuthStore | None = None,
    host_view: object | None = None,
    open_browser: Callable[[str], None] | None = None,
    timeout_seconds: float = 180.0,
) -> OAuthTokenSet:
    """Run the Google OAuth 2.0 Authorization Code + PKCE loopback flow."""
    verifier, challenge = generate_pkce_pair()
    state = secrets.token_urlsafe(24)

    server = _OAuthCallbackServer(("127.0.0.1", 0), _OAuthCallbackHandler)
    server.timeout = 1.0
    redirect_uri = f"http://127.0.0.1:{server.server_port}"
    auth_url = build_authorization_url(
        client_id=config.client_id,
        redirect_uri=redirect_uri,
        state=state,
        code_challenge=challenge,
    )

    dismiss_fn: Callable[[], None] | None = None
    is_dismissed_fn: Callable[[], bool] | None = None
    start_time = time.monotonic()
    deadline = start_time + timeout_seconds

    try:
        if open_browser is not None:
            open_browser(auth_url)
        else:
            safari_controls = _present_safari_vc(auth_url, host_view=host_view)
            if safari_controls is not None:
                dismiss_fn, is_dismissed_fn = safari_controls
            else:
                webbrowser.open(auth_url)

        while server.callback_path is None:
            now = time.monotonic()
            if now >= deadline:
                raise GoogleOAuthError("Timed out waiting for Google Sign-In.")
            if (
                is_dismissed_fn is not None
                and (now - start_time) >= 2.5
                and is_dismissed_fn()
            ):
                raise GoogleOAuthError("Sign-in cancelled.")
            server.handle_request()
    finally:
        server.server_close()
        if dismiss_fn is not None:
            try:
                dismiss_fn()
            except Exception:
                pass

    code = extract_code_from_callback_url(server.callback_path, expected_state=state)
    tokens = exchange_code_for_tokens(
        config=config,
        code=code,
        redirect_uri=redirect_uri,
        code_verifier=verifier,
    )
    if auth_store is not None:
        auth_store.save_tokens(tokens)
    return tokens
