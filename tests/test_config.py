from pathlib import Path

import pytest

from blogger_mcp_server.config import Settings, load_settings


def api_settings(**overrides):
    values = {
        "blogger_blog_url": "https://example.blogspot.com/",
        "blogger_auth_mode": "api_key",
        "blogger_api_key": "synthetic-secret",
    }
    values.update(overrides)
    return Settings(**values)


def test_api_key_settings_load():
    settings = api_settings()
    assert settings.blogger_api_key is not None
    assert settings.blogger_api_key.get_secret_value() == "synthetic-secret"


def test_invalid_blog_url_is_rejected():
    with pytest.raises(ValueError):
        api_settings(blogger_blog_url="https://example.com/page?secret=x")


def test_write_opt_in_rejected_in_api_key_mode():
    with pytest.raises(ValueError):
        api_settings(blogger_enable_writes=True)


def test_publish_always_rejected():
    with pytest.raises(ValueError):
        api_settings(blogger_enable_publish=True)


def test_http_transport_requires_loopback():
    with pytest.raises(ValueError):
        api_settings(mcp_transport="http", mcp_host="0.0.0.0")


def test_explicit_dotenv_path(tmp_path: Path, monkeypatch):
    dotenv = tmp_path / "custom.env"
    dotenv.write_text(
        "BLOGGER_BLOG_URL=https://example.blogspot.com/\n"
        "BLOGGER_AUTH_MODE=api_key\n"
        "BLOGGER_API_KEY=synthetic-secret\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("BLOGGER_AUTH_MODE", "api_key")
    settings = load_settings(dotenv)
    assert settings.blogger_blog_url == "https://example.blogspot.com/"


@pytest.mark.parametrize(
    "field,value",
    [
        ("MCP_PORT", "65536"),
        ("BLOGGER_AUTH_MODE", "unknown"),
        ("BLOGGER_BLOG_URL", "https://a b.com"),
        ("BLOGGER_BLOG_URL", "https://@example.com"),
        ("BLOGGER_BLOG_URL", "https://example.com:99999"),
        ("BLOGGER_REQUEST_TIMEOUT_SECONDS", "0"),
        ("BLOGGER_API_KEY", ""),
        ("BLOGGER_BLOG_URL", "https://[invalid"),
    ],
)
def test_safe_config_errors(tmp_path, monkeypatch, field, value):
    monkeypatch.setenv("BLOGGER_BLOG_URL", "https://example.com")
    monkeypatch.setenv("BLOGGER_API_KEY", "synthetic-marker")
    monkeypatch.setenv(field, value)
    with pytest.raises(ValueError, match=field) as exc:
        load_settings(tmp_path / "unused")
    assert "synthetic-marker" not in str(exc.value)


def test_repository_default_and_precedence(tmp_path, monkeypatch):
    from blogger_mcp_server import config

    (tmp_path / "pyproject.toml").touch()
    monkeypatch.setattr(config, "__file__", str(tmp_path / "src/blogger_mcp_server/config.py"))
    (tmp_path / ".env").write_text("BLOGGER_BLOG_URL=https://example.com\nBLOGGER_API_KEY=file")
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    (elsewhere / ".env").write_text("BLOGGER_BLOG_URL=https://wrong.example")
    monkeypatch.setenv("BLOGGER_API_KEY", "environment")
    settings = load_settings()
    assert settings.blogger_blog_url == "https://example.com"
    assert settings.blogger_api_key.get_secret_value() == "environment"


def test_missing_url_and_blank_oauth_path(tmp_path, monkeypatch):
    with pytest.raises(ValueError, match="BLOGGER_BLOG_URL"):
        load_settings(tmp_path / "unused")
    monkeypatch.setenv("BLOGGER_BLOG_URL", "http://example.com/")
    monkeypatch.setenv("BLOGGER_AUTH_MODE", "oauth")
    monkeypatch.setenv("GOOGLE_TOKEN_FILE", "")
    with pytest.raises(ValueError, match="GOOGLE_TOKEN_FILE"):
        load_settings(tmp_path / "unused")
    monkeypatch.setenv("GOOGLE_TOKEN_FILE", str(tmp_path / "token.json"))
    assert load_settings(tmp_path / "unused").blogger_auth_mode == "oauth"
    monkeypatch.setenv("BLOGGER_ENABLE_WRITES", "true")
    with pytest.raises(ValueError, match="BLOGGER_ENABLE_WRITES"):
        load_settings(tmp_path / "unused")
