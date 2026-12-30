import logging
from unittest.mock import Mock

import pytest
from fastmcp import Client

from blogger_mcp_server import blogger_client, server
from blogger_mcp_server.auth import ApiKeyProvider, OAuthProvider
from blogger_mcp_server.blogger_client import BloggerClient
from blogger_mcp_server.config import Settings
from blogger_mcp_server.errors import SafeBloggerError

URL = "https://example.blogspot.com/"
MARKER = "synthetic-private-marker"


@pytest.mark.parametrize("oauth", [False, True])
def test_service_authentication(monkeypatch, oauth, tmp_path, caplog):
    build = Mock()
    monkeypatch.setattr(blogger_client, "build", build)
    if oauth:
        provider = OAuthProvider(
            Settings(
                blogger_blog_url=URL,
                blogger_auth_mode="oauth",
                google_token_file=tmp_path / "token.json",
            )
        )
        monkeypatch.setattr(provider, "credentials", Mock(return_value=Mock()))
    else:
        provider = ApiKeyProvider(MARKER)
    with caplog.at_level(logging.DEBUG):
        BloggerClient(provider, 9).build_service()
        logging.getLogger("googleapiclient.http").debug(MARKER)
    assert MARKER not in caplog.text
    args = build.call_args.kwargs
    if oauth:
        assert "developerKey" not in args and args["http"].http.timeout == 9
    else:
        assert args["developerKey"] == MARKER and args["http"].timeout == 9


@pytest.mark.parametrize("returned", ["https://other.example", URL + "other", None, URL])
def test_blog_binding(monkeypatch, returned):
    service = Mock()
    blog = {"id": "42", "url": returned}
    service.blogs().getByUrl().execute.return_value = blog
    service.posts().list().execute.return_value = {"items": [{"id": "7", "body": MARKER}]}
    service.reset_mock()
    client = BloggerClient(ApiKeyProvider(MARKER), 1)
    monkeypatch.setattr(client, "build_service", Mock(return_value=service))
    if returned != URL:
        for read in [client.get_blog, lambda url: client.list_posts(url, 3)]:
            with pytest.raises(SafeBloggerError, match="NOT_FOUND"):
                read(URL)
        service.posts.assert_not_called()
    else:
        assert MARKER not in str(client.list_posts(URL, 3))
        service.blogs().getByUrl.assert_called_once_with(url=URL)
        args = service.posts().list.call_args.kwargs
        assert args["blogId"] == "42" and args["fetchBodies"] is False
        assert args["status"] == ["LIVE"]


@pytest.mark.asyncio
async def test_in_process_readonly_tools(tmp_path, caplog, capsys, monkeypatch):
    settings = Settings(
        blogger_blog_url=URL,
        blogger_auth_mode="oauth",
        blogger_oauth_access="readwrite",
        blogger_enable_writes=True,
        google_token_file=tmp_path / "token.json",
    )
    fake = Mock()
    fake.get_blog.return_value = {"id": "42"}
    fake.list_posts.return_value = {"posts": []}
    monkeypatch.setattr(server, "_runtime_client", fake)
    monkeypatch.setattr(server, "_runtime_settings", settings)
    async with Client(server.mcp) as client:
        assert {tool.name for tool in await client.list_tools()} == {
            "health_check",
            "get_blog",
            "list_posts",
            "get_post",
            "get_post_by_url",
            "search_posts",
            "list_labels",
        }
        for name in ["health_check", "get_blog", "list_posts"]:
            assert not (await client.call_tool(name, {})).is_error
        fake.get_blog.side_effect = RuntimeError(MARKER)
        with caplog.at_level(logging.DEBUG):
            result = await client.call_tool("get_blog", {}, raise_on_error=False)
        assert result.is_error and "INTERNAL_ERROR" in str(result.content)
        assert MARKER not in str(result.content) + caplog.text + capsys.readouterr().err


def test_installed_discovery_schema(monkeypatch):
    import httplib2

    def reply(self, uri, *args, **kwargs):
        if "/posts" in uri:
            assert "status=LIVE" in uri
            return httplib2.Response({"status": "200"}), b'{"items":[]}'
        return httplib2.Response(
            {"status": "200"}
        ), b'{"id":"42","url":"https://example.blogspot.com/"}'

    monkeypatch.setattr(httplib2.Http, "request", reply)
    assert BloggerClient(ApiKeyProvider(MARKER), 1).list_posts(URL, 1)["posts"] == []


def test_startup_error_is_redacted(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("BLOGGER_DOTENV_PATH", str(tmp_path / "unused"))
    monkeypatch.setenv("BLOGGER_API_KEY", MARKER)
    monkeypatch.setenv("BLOGGER_BLOG_URL", URL + "?value=" + MARKER)
    with pytest.raises(SystemExit) as exc:
        server.main()
    assert exc.value.code == 2
    output = capsys.readouterr()
    assert not output.out and "BLOGGER_BLOG_URL" in output.err and MARKER not in output.err


@pytest.mark.parametrize("transport", ["stdio", "http"])
def test_startup_transport(monkeypatch, transport):
    settings = Settings(blogger_blog_url=URL, blogger_api_key=MARKER, mcp_transport=transport)
    monkeypatch.setattr(server, "load_settings", lambda: settings)
    monkeypatch.setattr(server, "configure", Mock())
    run = Mock()
    monkeypatch.setattr(server.mcp, "run", run)
    server.main()
    expected = {"host": "127.0.0.1", "port": 8000} if transport == "http" else {}
    run.assert_called_once_with(transport=transport, show_banner=False, **expected)


def test_verified_custom_domain(monkeypatch):
    service = Mock()
    canonical = "https://blog.example.org/"
    blogs = service.blogs()
    blogs.getByUrl.return_value.execute.return_value = {"id": "42", "url": canonical}
    blogs.get.return_value.execute.return_value = {"id": "42", "url": canonical.rstrip("/")}
    service.posts().list.return_value.execute.return_value = {"items": []}
    client = BloggerClient(ApiKeyProvider(MARKER), 1)
    monkeypatch.setattr(client, "build_service", Mock(return_value=service))

    assert client.get_blog(URL)["url"] == canonical
    blogs.getByUrl.assert_called_once_with(url=URL)
    blogs.get.assert_called_once_with(blogId="42", fields="id,url")
    assert client.list_posts(URL, 3)["posts"] == []
    assert service.posts().list.call_args.kwargs["blogId"] == "42"


@pytest.mark.parametrize(
    "confirmation",
    [
        {"id": "99", "url": "https://blog.example.org/"},
        {"id": "42", "url": "https://unrelated.example/"},
        {"id": "42"},
    ],
)
def test_unconfirmed_custom_domain_blocks_posts(monkeypatch, confirmation):
    service = Mock()
    blogs = service.blogs()
    blogs.getByUrl.return_value.execute.return_value = {
        "id": "42",
        "url": "https://blog.example.org/",
    }
    blogs.get.return_value.execute.return_value = confirmation
    client = BloggerClient(ApiKeyProvider(MARKER), 1)
    monkeypatch.setattr(client, "build_service", Mock(return_value=service))

    with pytest.raises(SafeBloggerError, match="NOT_FOUND"):
        client.list_posts(URL, 3)
    service.posts.assert_not_called()
