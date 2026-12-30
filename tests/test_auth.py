import json
import stat

import pytest

from blogger_mcp_server.auth import READONLY_SCOPE, SecureTokenStore
from blogger_mcp_server.errors import SafeBloggerError


def test_token_store_permissions_and_atomic_save(tmp_path):
    token = tmp_path / "secure" / "token.json"
    store = SecureTokenStore(token)
    store.save({"refresh_token": "synthetic-refresh", "access_token": "synthetic-access"})

    assert stat.S_IMODE(token.stat().st_mode) == 0o600
    assert stat.S_IMODE(token.parent.stat().st_mode) == 0o700
    assert json.loads(token.read_text())["refresh_token"] == "synthetic-refresh"


def test_refresh_token_is_not_overwritten(tmp_path):
    token = tmp_path / "token.json"
    store = SecureTokenStore(token)
    store.save({"refresh_token": "original-refresh", "access_token": "old-access"})
    store.save({"refresh_token": "", "access_token": "new-access"})

    assert json.loads(token.read_text())["refresh_token"] == "original-refresh"


def test_symlink_token_is_rejected(tmp_path):
    target = tmp_path / "target.json"
    target.write_text("{}", encoding="utf-8")
    link = tmp_path / "token.json"
    link.symlink_to(target)

    with pytest.raises(SafeBloggerError):
        SecureTokenStore(link).load()


def test_scope_constants_are_expected():
    assert READONLY_SCOPE.endswith("/blogger.readonly")
