"""Unit tests for Google Drive OAuth 2.0 PKCE helpers and token storage."""

from __future__ import annotations

import base64
import hashlib
import io
import json
import threading
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from unittest.mock import patch

import pytest

from organista.gdrive_auth import (
    DRIVE_READONLY_SCOPE,
    GoogleAuthStore,
    GoogleOAuthError,
    OAuthClientConfig,
    OAuthTokenSet,
    build_authorization_url,
    exchange_code_for_tokens,
    extract_code_from_callback_url,
    generate_pkce_pair,
    refresh_access_token,
    run_loopback_oauth_flow,
)


def test_oauth_client_config_parses_supported_shapes() -> None:
    installed_json = json.dumps(
        {
            "installed": {
                "client_id": "abc.apps.googleusercontent.com",
                "client_secret": "sec-123",
            }
        }
    )
    cfg = OAuthClientConfig.from_json_text(installed_json)
    assert cfg.client_id == "abc.apps.googleusercontent.com"
    assert cfg.client_secret == "sec-123"

    web_json = json.dumps({"web": {"client_id": "  web-id  ", "client_secret": ""}})
    cfg_web = OAuthClientConfig.from_json_text(web_json)
    assert cfg_web.client_id == "web-id"
    assert cfg_web.client_secret is None

    flat_json = json.dumps({"client_id": "flat-id"})
    cfg_flat = OAuthClientConfig.from_json_text(flat_json)
    assert cfg_flat.client_id == "flat-id"
    assert cfg_flat.client_secret is None

    with pytest.raises(ValueError, match="Invalid OAuth credentials JSON"):
        OAuthClientConfig.from_json_text("{bad json")

    with pytest.raises(ValueError, match="missing a non-empty 'client_id'"):
        OAuthClientConfig.from_json_text(json.dumps({"installed": {}}))


def test_generate_pkce_pair_matches_s256_digest() -> None:
    verifier, challenge = generate_pkce_pair()
    expected = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest())
        .rstrip(b"=")
        .decode("ascii")
    )
    assert len(verifier) >= 43
    assert challenge == expected
    assert "=" not in challenge


def test_build_authorization_url_contains_expected_params() -> None:
    url = build_authorization_url(
        client_id="client-1",
        redirect_uri="http://127.0.0.1:9999",
        state="state-xyz",
        code_challenge="chal-123",
    )
    parsed = urllib.parse.urlsplit(url)
    query = urllib.parse.parse_qs(parsed.query)
    assert parsed.scheme == "https"
    assert parsed.netloc == "accounts.google.com"
    assert query["client_id"] == ["client-1"]
    assert query["redirect_uri"] == ["http://127.0.0.1:9999"]
    assert query["response_type"] == ["code"]
    assert query["scope"] == [DRIVE_READONLY_SCOPE]
    assert query["state"] == ["state-xyz"]
    assert query["code_challenge"] == ["chal-123"]
    assert query["code_challenge_method"] == ["S256"]
    assert query["access_type"] == ["offline"]
    assert query["prompt"] == ["consent"]


def test_extract_code_from_callback_url() -> None:
    assert (
        extract_code_from_callback_url(
            "http://127.0.0.1:54321/?code=auth-code&state=s1",
            expected_state="s1",
        )
        == "auth-code"
    )
    assert extract_code_from_callback_url("/?code=rel-code&state=s2", expected_state="s2") == (
        "rel-code"
    )
    assert extract_code_from_callback_url("raw-auth-code") == "raw-auth-code"

    with pytest.raises(GoogleOAuthError, match="OAuth state mismatch"):
        extract_code_from_callback_url("http://127.0.0.1:1234/?code=c&state=wrong", "expected")

    with pytest.raises(GoogleOAuthError, match="Google OAuth error: access_denied"):
        extract_code_from_callback_url("http://127.0.0.1:1234/?error=access_denied", "s1")


def test_exchange_and_refresh_tokens_with_mock_http() -> None:
    cfg = OAuthClientConfig(client_id="cid", client_secret="csec")
    exchange_body = json.dumps(
        {
            "access_token": "acc-1",
            "refresh_token": "ref-1",
            "expires_in": 3600,
            "token_type": "Bearer",
        }
    ).encode("utf-8")

    with patch("urllib.request.urlopen", return_value=io.BytesIO(exchange_body)) as mock_open:
        tokens = exchange_code_for_tokens(
            cfg,
            code="code-1",
            redirect_uri="http://127.0.0.1:8080",
            code_verifier="ver-1",
        )
        req = mock_open.call_args[0][0]
        form = urllib.parse.parse_qs(req.data.decode("utf-8"))
        assert form["grant_type"] == ["authorization_code"]
        assert form["client_secret"] == ["csec"]
        assert tokens.access_token == "acc-1"
        assert tokens.refresh_token == "ref-1"
        assert tokens.expires_at is not None and not tokens.is_expired()

    refresh_body = json.dumps({"access_token": "acc-2", "expires_in": 3600}).encode("utf-8")
    with patch("urllib.request.urlopen", return_value=io.BytesIO(refresh_body)):
        refreshed = refresh_access_token(cfg, refresh_token="ref-1")
        assert refreshed.access_token == "acc-2"
        assert refreshed.refresh_token == "ref-1"

    http_err = urllib.error.HTTPError(
        url="https://oauth2.googleapis.com/token",
        code=400,
        msg="Bad Request",
        hdrs=None,  # type: ignore[arg-type]
        fp=io.BytesIO(
            json.dumps({"error": "invalid_grant", "error_description": "Token expired"}).encode(
                "utf-8"
            )
        ),
    )
    with patch("urllib.request.urlopen", side_effect=http_err):
        with pytest.raises(GoogleOAuthError, match=r"400.*invalid_grant: Token expired"):
            refresh_access_token(cfg, refresh_token="bad-ref")


def test_google_auth_store_file_roundtrip(tmp_path: Path) -> None:
    store = GoogleAuthStore(config_dir=tmp_path, use_keychain=False)
    assert store.load_client_config() is None
    assert store.load_tokens() is None

    cfg = OAuthClientConfig(client_id="cid-store", client_secret="sec-store")
    store.save_client_config(cfg)
    assert store.load_client_config() == cfg

    tokens = OAuthTokenSet(access_token="tok-1", refresh_token="ref-1", expires_at=9999999999.0)
    store.save_tokens(tokens)
    loaded = store.load_tokens()
    assert loaded is not None
    assert loaded.access_token == "tok-1"
    assert loaded.refresh_token == "ref-1"

    store.clear_tokens()
    assert store.load_tokens() is None
    assert store.load_client_config() == cfg


def test_run_loopback_oauth_flow_end_to_end(tmp_path: Path) -> None:
    store = GoogleAuthStore(config_dir=tmp_path, use_keychain=False)
    cfg = OAuthClientConfig(client_id="cid-loop", client_secret="sec-loop")
    token_resp = json.dumps(
        {"access_token": "loop-access", "refresh_token": "loop-refresh", "expires_in": 3600}
    ).encode("utf-8")

    def fake_open_browser(auth_url: str) -> None:
        query = urllib.parse.parse_qs(urllib.parse.urlsplit(auth_url).query)
        redirect_uri = query["redirect_uri"][0]
        state = query["state"][0]
        callback = f"{redirect_uri}/?code=auth123&state={urllib.parse.quote(state)}"

        def _hit_callback() -> None:
            with urllib.request.urlopen(callback, timeout=5.0) as resp:
                resp.read()

        threading.Thread(target=_hit_callback, daemon=True).start()

    real_urlopen = urllib.request.urlopen

    def selective_urlopen(req, timeout=15.0):
        target_url = req if isinstance(req, str) else req.full_url
        if target_url.startswith("http://127.0.0.1:"):
            return real_urlopen(req, timeout=timeout)
        assert "oauth2.googleapis.com/token" in target_url
        return io.BytesIO(token_resp)

    with patch("urllib.request.urlopen", side_effect=selective_urlopen):
        tokens = run_loopback_oauth_flow(
            cfg,
            auth_store=store,
            open_browser=fake_open_browser,
            timeout_seconds=10.0,
        )

    assert tokens.access_token == "loop-access"
    assert tokens.refresh_token == "loop-refresh"
    stored = store.load_tokens()
    assert stored is not None and stored.access_token == "loop-access"
