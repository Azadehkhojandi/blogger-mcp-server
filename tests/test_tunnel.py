import importlib.util
import subprocess
from pathlib import Path
from unittest.mock import Mock

import pytest
from fastmcp import Client
from fastmcp.client.transports import StdioTransport

from blogger_mcp_server.auth import READONLY_SCOPE, READWRITE_SCOPE, SecureTokenStore

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/start_tunnel.py"
spec = importlib.util.spec_from_file_location("start_tunnel", SCRIPT)
tunnel = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tunnel)
KEY = "synthetic-control-plane-secret"


@pytest.fixture
def configured(tmp_path, monkeypatch):
    path = tmp_path / "private folder" / "token.json"
    store = SecureTokenStore(path)
    store.save(
        {
            "token": "synthetic-access",
            "refresh_token": "synthetic-refresh",
            "client_id": "synthetic-client",
            "client_secret": "synthetic-secret",
            "expiry": "2099-01-01T00:00:00Z",
            "scopes": [READONLY_SCOPE],
            "granted_scopes": [READONLY_SCOPE],
        }
    )
    for key, value in {
        "BLOGGER_DOTENV_PATH": str(tmp_path / "unused"),
        "BLOGGER_AUTH_MODE": "oauth",
        "BLOGGER_BLOG_URL": "https://example.org/",
        "GOOGLE_TOKEN_FILE": str(path),
        "OPENAI_TUNNEL_ID": "tunnel_example",
        "CONTROL_PLANE_API_KEY": KEY,
        "TUNNEL_CLIENT": "/bin/echo",
    }.items():
        monkeypatch.setenv(key, value)
    return store


@pytest.mark.parametrize(
    "name,value",
    [
        ("BLOGGER_AUTH_MODE", "api_key"),
        ("BLOGGER_OAUTH_ACCESS", "readwrite"),
        ("BLOGGER_ENABLE_WRITES", "true"),
        ("BLOGGER_ENABLE_PUBLISH", "true"),
        ("MCP_TRANSPORT", "http"),
        ("OPENAI_TUNNEL_ID", "invalid"),
        ("TUNNEL_CLIENT", "/nonexistent/tunnel-client"),
    ],
)
def test_invalid_prerequisites_never_start(configured, monkeypatch, name, value):
    monkeypatch.setenv("BLOGGER_API_KEY", "synthetic")
    monkeypatch.setenv(name, value)
    run = Mock()
    monkeypatch.setattr(subprocess, "run", run)
    with pytest.raises(tunnel.TunnelError):
        tunnel.launch(demo=False, check=False)
    run.assert_not_called()


@pytest.mark.parametrize("grant", [None, [READWRITE_SCOPE], [READONLY_SCOPE, READWRITE_SCOPE]])
def test_rejects_unverified_or_broad_grant(configured, grant):
    configured.save(configured.load() | {"granted_scopes": grant})
    with pytest.raises(tunnel.TunnelError, match="GOOGLE_TOKEN_FILE"):
        tunnel.live_settings()


@pytest.mark.parametrize("check,fail", [(True, False), (False, False), (False, True)])
def test_tunnel_lifecycle(configured, monkeypatch, capsys, check, fail):
    stages = []
    profiles = []

    def run(args, *, env, **kwargs):
        stage = args[1]
        stages.append(stage)
        directory = Path(args[args.index("--profile-dir") + 1])
        profiles.append(directory)
        assert directory.stat().st_mode & 0o077 == 0
        assert KEY not in str(args)
        assert ("CONTROL_PLANE_API_KEY" in env) == (stage != "init")
        assert "GOOGLE_TOKEN_FILE" not in env
        script = (directory / "serve").read_text()
        assert KEY not in script and "synthetic-secret" not in script
        assert "BLOGGER_OAUTH_ACCESS=readonly" in script
        if fail and stage == "doctor":
            raise subprocess.CalledProcessError(1, args, stderr=KEY)

    monkeypatch.setattr(subprocess, "run", run)
    if fail:
        with pytest.raises(tunnel.TunnelError, match="doctor") as exc:
            tunnel.launch(demo=False, check=check)
        assert KEY not in str(exc.value)
    else:
        tunnel.launch(demo=False, check=check)
    assert stages == (["init", "doctor"] if check or fail else ["init", "doctor", "run"])
    assert len(set(profiles)) == 1 and not profiles[0].exists()
    captured = capsys.readouterr()
    assert KEY not in captured.out + captured.err


def test_demo_skips_google_settings(monkeypatch):
    monkeypatch.setenv("TUNNEL_CLIENT", "/bin/echo")
    monkeypatch.delenv("OPENAI_TUNNEL_ID", raising=False)
    monkeypatch.delenv("CONTROL_PLANE_API_KEY", raising=False)
    monkeypatch.setattr("builtins.input", lambda _: "tunnel_example")
    monkeypatch.setattr(tunnel.getpass, "getpass", lambda _: KEY)
    monkeypatch.setattr(tunnel, "load_settings", Mock(side_effect=AssertionError))
    run = Mock()
    monkeypatch.setattr(subprocess, "run", run)
    tunnel.launch(demo=True, check=False)
    assert run.call_args.kwargs["env"]["CONTROL_PLANE_API_KEY"] == KEY
    assert "blogger-demo" in run.call_args.args[0]


@pytest.mark.asyncio
@pytest.mark.parametrize("demo", [True, False])
async def test_stdio_launcher(tmp_path, configured, demo):
    launcher = tunnel.write_launcher(tmp_path, None if demo else tunnel.live_settings())
    transport = StdioTransport(
        command=str(launcher),
        args=[],
        env={
            "CONTROL_PLANE_API_KEY": KEY,
            "MCP_TRANSPORT": "invalid",
            "BLOGGER_BLOG_URL": "invalid",
            "BLOGGER_ENABLE_PUBLISH": "true",
        },
    )
    async with Client(transport) as client:
        assert {t.name for t in await client.list_tools()} == {
            "health_check",
            "get_blog",
            "list_posts",
            "get_post",
            "get_post_by_url",
            "search_posts",
            "list_labels",
        }
        assert (await client.call_tool("health_check", {})).structured_content[
            "status"
        ] == "healthy"
        if demo:
            assert (await client.call_tool("get_blog", {})).structured_content[
                "name"
            ] == "Sample garden"
            posts = (await client.call_tool("list_posts", {})).structured_content["posts"]
            assert posts[0]["title"] == "Growing thyme"
            article = (await client.call_tool("get_post", {"post_id": "7"})).structured_content
            assert (
                article
                == (
                    await client.call_tool("get_post_by_url", {"url": posts[0]["url"]})
                ).structured_content
            )
            assert (await client.call_tool("list_labels", {})).structured_content["labels"] == [
                {"label": "Herbs", "count": 1}
            ]
            assert (await client.call_tool("search_posts", {"query": "thyme"})).structured_content[
                "posts"
            ] == posts
        denied = await client.call_tool(
            "create_draft",
            {"request_id": "offline", "title": "Example", "content_html": "Example"},
            raise_on_error=False,
        )
        assert denied.is_error and "ACCESS_DENIED" in str(denied.content)


def test_draft_tunnel_requires_explicit_access(configured, monkeypatch, tmp_path):
    with pytest.raises(tunnel.TunnelError):
        tunnel.live_settings(drafts=True)
    monkeypatch.setenv("BLOGGER_OAUTH_ACCESS", "readwrite")
    monkeypatch.setenv("BLOGGER_ENABLE_WRITES", "true")
    with pytest.raises(tunnel.TunnelError):
        tunnel.live_settings(drafts=True)
    configured.save(
        configured.load() | {"granted_scopes": [READWRITE_SCOPE], "scopes": [READWRITE_SCOPE]}
    )
    with pytest.raises(tunnel.TunnelError):
        tunnel.live_settings()
    settings = tunnel.live_settings(drafts=True)
    script = tunnel.write_launcher(tmp_path, settings).read_text()
    assert "BLOGGER_OAUTH_ACCESS=readwrite" in script
    assert "BLOGGER_ENABLE_WRITES=true" in script
    assert "BLOGGER_ENABLE_PUBLISH=false" in script
    assert "--approve-drafts" in script
    assert KEY not in script and "synthetic-secret" not in script
    monkeypatch.setenv("BLOGGER_ENABLE_WRITES", "false")
    with pytest.raises(tunnel.TunnelError):
        tunnel.live_settings(drafts=True)


@pytest.mark.parametrize(
    "reply,outcome",
    [
        ("abc123\n", "APPROVED"),
        (" abc123 \n", "APPROVED"),
        ("\u00a0abc123\u00a0\n", "APPROVED"),
        ("\n", "DECLINED"),
        ("abc123", "INCOMPLETE"),
        ("abc 123\n", "MISMATCH"),
        ("abc123x\n", "MISMATCH"),
        ("abc124\n", "MISMATCH"),
        ("abc123\n", "EXPIRED"),
        (None, "EXPIRED"),
    ],
)
def test_local_approval(monkeypatch, reply, outcome):
    from blogger_mcp_server import approval

    terminal = Mock()
    terminal.readline.return_value = reply
    elapsed = 46 if outcome == "EXPIRED" else 2
    monkeypatch.setattr(approval, "monotonic", Mock(side_effect=[0, elapsed]))
    handle = Mock()
    handle.__enter__ = Mock(return_value=terminal)
    handle.__exit__ = Mock(return_value=False)
    monkeypatch.setattr(approval, "open", Mock(return_value=handle), raising=False)
    monkeypatch.setattr(approval.secrets, "token_hex", lambda _: "abc123")
    monkeypatch.setattr(approval.os, "tcgetpgrp", lambda _: approval.os.getpgrp())
    monkeypatch.setattr(approval.select, "select", lambda *args: ([terminal] if reply else [],))
    args = {"title": "A\x1b[2J", "page_token": KEY}
    assert approval.approve_draft("create_draft", args).name == outcome
    prompt = terminal.write.call_args_list[0].args[0]
    assert "create_draft" in prompt and KEY not in prompt and "\x1b" not in prompt


def test_approval_without_terminal(monkeypatch):
    from blogger_mcp_server import approval

    monkeypatch.setattr(approval, "open", Mock(side_effect=OSError), raising=False)
    assert approval.approve_draft("list_drafts", {}).name == "UNAVAILABLE"


def test_overlapping_approval():
    from blogger_mcp_server import approval

    with approval._prompt:
        assert approval.approve_draft("create_draft", {}).name == "BUSY"
