import json
import logging
import runpy
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow

from blogger_mcp_server.auth import READONLY_SCOPE, READWRITE_SCOPE, OAuthProvider, SecureTokenStore
from blogger_mcp_server.config import Settings
from blogger_mcp_server.errors import SafeBloggerError

MARKER = "synthetic-private-marker"


@pytest.fixture
def provider(tmp_path):
    return OAuthProvider(
        Settings(
            blogger_blog_url="https://example.com",
            blogger_auth_mode="oauth",
            google_token_file=tmp_path / "token.json",
            blogger_request_timeout_seconds=7,
        )
    )


def token(scope=READONLY_SCOPE):
    return {
        "token": MARKER,
        "refresh_token": "synthetic",
        "client_id": "example",
        "client_secret": MARKER,
        "expiry": "2099-01-01T00:00:00Z",
        "scopes": [scope],
        "granted_scopes": [scope],
    }


@pytest.mark.parametrize(
    "changes",
    [
        {"granted_scopes": [READWRITE_SCOPE]},
        {"granted_scopes": None},
        {"granted_scopes": [READONLY_SCOPE, READWRITE_SCOPE]},
        {"scopes": [READWRITE_SCOPE]},
        {"expiry": 123},
        {"refresh_token": ""},
        {"client_secret": None},
    ],
)
def test_invalid_token(provider, changes):
    provider.store.save(token() | changes)
    with pytest.raises(SafeBloggerError, match="REAUTHENTICATION_REQUIRED"):
        provider.credentials()


def test_missing_and_corrupt(provider):
    with pytest.raises(SafeBloggerError, match="REAUTHENTICATION_REQUIRED"):
        provider.credentials()
    provider.store.save(token())
    provider.store.path.write_bytes(b"\xff")
    with pytest.raises(SafeBloggerError, match="REAUTHENTICATION_REQUIRED"):
        provider.credentials()


def test_unsafe_permissions(provider):
    provider.store.save(token())
    for path, mode in [(provider.store.path, 0o644), (provider.store.path.parent, 0o755)]:
        original = path.stat().st_mode
        path.chmod(mode)
        try:
            with pytest.raises(SafeBloggerError, match="CONFIGURATION_ERROR"):
                provider.credentials()
            assert path.stat().st_mode & 0o777 == mode
        finally:
            path.chmod(original)


def test_atomic_failure(provider, monkeypatch):
    provider.store.save(token())
    monkeypatch.setattr("os.replace", Mock(side_effect=OSError(MARKER)))
    with pytest.raises(SafeBloggerError, match="CONFIGURATION_ERROR"):
        provider.store.save(token(READWRITE_SCOPE))
    assert provider.store.load() == token()
    assert not list(provider.store.path.parent.glob(".blogger-token-*"))


def test_reuse_and_concurrent_refresh(provider, monkeypatch):
    response = SimpleNamespace(
        status=200,
        data=json.dumps(
            {"access_token": "new", "expires_in": 3600, "scope": READONLY_SCOPE}
        ).encode(),
        headers={},
    )
    transport = Mock(return_value=response)
    monkeypatch.setattr(Request, "__call__", transport)
    provider.store.save(token())
    assert provider.credentials().token == MARKER
    transport.assert_not_called()
    provider.store.save(token() | {"expiry": "2000-01-01T00:00:00Z"})
    with ThreadPoolExecutor(2) as pool:
        results = list(
            pool.map(lambda _: OAuthProvider(provider.settings).credentials().token, range(2))
        )
    assert results == ["new", "new"]
    transport.assert_called_once()
    assert transport.call_args.kwargs["timeout"] == 7
    assert provider.store.load()["refresh_token"] == "synthetic"
    assert provider.credentials().token == "new"


@pytest.mark.parametrize(
    "error,code",
    [
        (TimeoutError(MARKER), "UPSTREAM_TIMEOUT"),
        (
            SimpleNamespace(status=400, data=b'{"error":"invalid_grant"}', headers={}),
            "REAUTHENTICATION_REQUIRED",
        ),
        (
            SimpleNamespace(
                status=200,
                data=json.dumps(
                    {"access_token": "new", "expires_in": 3600, "scope": READWRITE_SCOPE}
                ).encode(),
                headers={},
            ),
            "REAUTHENTICATION_REQUIRED",
        ),
    ],
)
def test_failed_refresh(provider, monkeypatch, error, code, caplog):
    provider.store.save(token() | {"expiry": "2000-01-01T00:00:00Z"})
    transport = Mock(side_effect=[error])
    monkeypatch.setattr(Request, "__call__", transport)
    with caplog.at_level(logging.DEBUG), pytest.raises(SafeBloggerError, match=code) as exc:
        provider.credentials()
    transport.assert_called_once()
    assert provider.store.load()["token"] == MARKER
    assert MARKER not in caplog.text + str(exc.value)


@pytest.mark.parametrize(
    "outcome,status",
    [
        ("readonly", 0),
        ("readwrite", 0),
        ("cancel", 130),
        ("denied", 1),
        ("missing", 1),
        ("wrong", 1),
        ("unknown", 1),
        ("storage", 1),
        ("unsafe", 2),
    ],
)
def test_consent(tmp_path, monkeypatch, outcome, status, capsys, caplog):
    main = runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts/authenticate.py"))[
        "main"
    ]
    client = tmp_path / "client.json"
    client.write_text(
        json.dumps(
            {
                "installed": {
                    "client_id": "example",
                    "client_secret": MARKER,
                    "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                    "token_uri": "https://oauth2.googleapis.com/token",
                }
            }
        )
    )
    client.chmod(0o644 if outcome == "unsafe" else 0o600)
    path = tmp_path / "token.json"
    access = "readwrite" if outcome == "readwrite" else "readonly"
    scope = READWRITE_SCOPE if access == "readwrite" else READONLY_SCOPE
    for key, value in {
        "BLOGGER_BLOG_URL": "https://example.com",
        "BLOGGER_AUTH_MODE": "oauth",
        "BLOGGER_DOTENV_PATH": str(tmp_path / "absent"),
        "BLOGGER_OAUTH_ACCESS": access,
        "GOOGLE_CLIENT_SECRETS_FILE": str(client),
        "GOOGLE_TOKEN_FILE": str(path),
    }.items():
        monkeypatch.setenv(key, value)

    def consent(flow, **kwargs):
        logging.getLogger("google_auth_oauthlib.flow").info(MARKER)
        if outcome == "cancel":
            raise KeyboardInterrupt()
        if outcome == "denied":
            raise ValueError(MARKER)
        granted = {"wrong": [READWRITE_SCOPE], "unknown": None}.get(outcome, [scope])
        return Credentials(
            MARKER,
            refresh_token=None if outcome == "missing" else "synthetic",
            scopes=[scope],
            granted_scopes=granted,
            expiry=datetime.now(UTC).replace(tzinfo=None) + timedelta(hours=1),
            client_id="example",
            client_secret=MARKER,
        )

    callback = Mock(side_effect=consent)
    monkeypatch.setattr(
        InstalledAppFlow, "run_local_server", lambda self, **kw: callback(self, **kw)
    )
    if outcome == "storage":
        monkeypatch.setattr(SecureTokenStore, "save", Mock(side_effect=OSError(MARKER)))
    with caplog.at_level(logging.DEBUG):
        assert main() == status
    output = capsys.readouterr()
    assert MARKER not in output.out + output.err + caplog.text
    if status:
        assert not path.exists() and not output.out
    else:
        flow = callback.call_args.args[0]
        options = callback.call_args.kwargs
        assert flow.oauth2session.scope == [scope] and flow.autogenerate_code_verifier
        assert options["port"] == 0 and options["host"] == "127.0.0.1"
        assert options["access_type"] == "offline" and not options["authorization_prompt_message"]
        assert SecureTokenStore(path).load()["granted_scopes"] == [scope]
        settings = Settings(
            blogger_blog_url="https://example.com",
            blogger_auth_mode="oauth",
            blogger_oauth_access=access,
            google_token_file=path,
        )
        assert OAuthProvider(settings).credentials().token == MARKER
        settings.blogger_oauth_access = "readonly" if access == "readwrite" else "readwrite"
        with pytest.raises(SafeBloggerError, match="REAUTHENTICATION_REQUIRED"):
            OAuthProvider(settings).credentials()


def test_near_expiry_requires_verified_refresh(provider, monkeypatch):
    expiry = datetime.now(UTC).replace(tzinfo=None) + timedelta(minutes=4)
    provider.store.save(token() | {"expiry": expiry.isoformat() + "Z"})
    transport = Mock(
        return_value=SimpleNamespace(
            status=200, headers={}, data=b'{"access_token":"synthetic","expires_in":3600}'
        )
    )
    monkeypatch.setattr(Request, "__call__", transport)
    with pytest.raises(SafeBloggerError, match="REAUTHENTICATION_REQUIRED"):
        provider.credentials()
    transport.assert_called_once()
    assert provider.store.load()["token"] == MARKER


def test_unsafe_locations(tmp_path, monkeypatch):
    from blogger_mcp_server import auth

    root = tmp_path / "checkout"
    monkeypatch.setattr(auth, "repository_root", lambda: root)
    link = tmp_path / "alias"
    link.symlink_to(root, target_is_directory=True)
    for path in (root / "token.json", link / "child/token.json"):
        with pytest.raises(SafeBloggerError, match="CONFIGURATION_ERROR"):
            SecureTokenStore(path).save(token())
    assert not root.exists()
