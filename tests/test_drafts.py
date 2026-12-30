import json
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import Mock

import httplib2
import pytest
from fastmcp import Client

from blogger_mcp_server import server
from blogger_mcp_server.auth import READWRITE_SCOPE, SecureTokenStore
from blogger_mcp_server.config import Settings
from blogger_mcp_server.errors import SafeBloggerError

URL = "https://example.org/"
DRAFT = {
    "blog": {"id": "42"},
    "id": "7",
    "status": "DRAFT",
    "etag": '"v1"',
    "title": "Test",
    "content": "<p>Hello</p>",
    "labels": ["A"],
}
ROLE = {"blog": {"id": "42"}, "blog_user_info": {"blogId": "42", "userId": "123", "role": "AUTHOR"}}
ACCESS = {
    "post": DRAFT,
    "post_user_info": {"blogId": "42", "postId": "7", "userId": "123", "hasEditAccess": True},
}
CREATE = {
    "title": " Test ",
    "content_html": "<p>Hello</p>",
    "labels": [" A ", "A"],
    "request_id": "request-1",
}


@pytest.fixture
def context(tmp_path, monkeypatch):
    token = tmp_path / "token.json"
    SecureTokenStore(token).save(
        {
            "token": "synthetic-token",
            "refresh_token": "synthetic",
            "client_id": "example",
            "client_secret": "synthetic",
            "expiry": "2099-01-01T00:00:00Z",
            "scopes": [READWRITE_SCOPE],
            "granted_scopes": [READWRITE_SCOPE],
        }
    )
    settings = Settings(
        blogger_blog_url=URL,
        blogger_auth_mode="oauth",
        blogger_oauth_access="readwrite",
        blogger_enable_writes=True,
        google_token_file=token,
    )
    monkeypatch.setattr(server, "_runtime_settings", settings)
    monkeypatch.setattr(server, "_runtime_client", None)
    responses = {"role": ROLE, "access": ACCESS, "drafts": {"items": [DRAFT]}}

    def read(self, uri, method="GET", **kwargs):
        assert method == "GET"
        if "/users/self/" in uri:
            data = responses["access" if "/posts/" in uri else "role"]
        elif "/posts/7" in uri:
            assert "view=ADMIN" in uri
            data = responses["admin_post"]
        elif "/posts" in uri:
            assert "status=DRAFT" in uri and "fetchBodies=false" in uri
            data = responses["drafts"]
        else:
            data = {"id": "42", "url": URL}
        return httplib2.Response({"status": "200"}), json.dumps(data).encode()

    monkeypatch.setattr(httplib2.Http, "request", read)
    connection = Mock()
    reply = connection.getresponse.return_value
    reply.status = 200
    reply.read.return_value = json.dumps(DRAFT).encode()
    monkeypatch.setattr("http.client.HTTPSConnection", Mock(return_value=connection))
    return settings, responses, connection


@pytest.mark.asyncio
async def test_discovery_and_revocation(context):
    _, responses, connection = context
    async with Client(server.mcp) as client:
        names = {tool.name for tool in await client.list_tools()}
        assert {"get_draft", "list_drafts", "preview_draft", "create_draft"} <= names
        assert not {"publish", "update_draft", "set_draft_labels"} & names
        assert not (await client.call_tool("get_draft", {"draft_id": "7"})).is_error
        result = await client.call_tool(
            "create_draft", CREATE | {"publish": True}, raise_on_error=False
        )
        assert result.is_error
        responses["role"] = {
            "blog": {"id": "42"},
            "blog_user_info": ROLE["blog_user_info"] | {"role": "READER"},
        }
        assert "create_draft" not in {tool.name for tool in await client.list_tools()}
        assert (await client.call_tool("create_draft", CREATE, raise_on_error=False)).is_error
        connection.request.assert_not_called()


@pytest.mark.parametrize(
    "field,value",
    [
        ("blogger_enable_writes", False),
        ("mcp_transport", "http"),
        ("blogger_auth_mode", "api_key"),
        ("blogger_oauth_access", "readonly"),
        ("blogger_enable_publish", True),
    ],
)
def test_denied_modes(context, field, value):
    settings, _, connection = context
    setattr(settings, field, value)
    with pytest.raises(SafeBloggerError, match="ACCESS_DENIED"):
        server.create_draft(**CREATE)
    connection.request.assert_not_called()


@pytest.mark.parametrize(
    "change", [{"status": "LIVE"}, {"status": "SCHEDULED"}, {"blog": {"id": "123"}}, {"id": "99"}]
)
def test_draft_identity(context, change):
    _, responses, _ = context
    responses["access"] = ACCESS | {"post": DRAFT | change}
    with pytest.raises(SafeBloggerError, match="NOT_FOUND"):
        server.get_draft("7")
    assert server.list_drafts()["drafts"] == []


def test_only_editable_drafts_and_escaped_preview(context):
    _, responses, connection = context
    responses["access"] = ACCESS | {
        "post": DRAFT | {"content": "<script>x</script>", "title": "<b>"}
    }
    assert "<" not in str(server.preview_draft("7"))
    assert "content" not in str(server.list_drafts()["drafts"])
    responses["access"] = ACCESS | {
        "post_user_info": ACCESS["post_user_info"] | {"hasEditAccess": False}
    }
    assert server.list_drafts()["drafts"] == []
    connection.request.assert_not_called()


@pytest.mark.parametrize(
    "change",
    [
        {"title": "  "},
        {"labels": ["a,b"]},
        {"labels": ["a\n"]},
        {"content_html": "<p> </p>"},
        {"content_html": "<svg onload=x />"},
        {"content_html": '<a href="javascript:alert(1)">a</a>'},
        {"content_html": "<p onclick='x'>hi</p>"},
        {"content_html": "<script>secret-marker</script>"},
        {"request_id": ""},
    ],
)
def test_bad_payload(context, change):
    with pytest.raises(SafeBloggerError, match="INVALID_REQUEST") as exc:
        server.create_draft(**(CREATE | change))
    assert "secret-marker" not in str(exc.value)
    context[2].request.assert_not_called()


def test_create_and_replay(context, monkeypatch):
    settings, _, connection = context
    result = server.create_draft(**CREATE)
    assert result["id"] == "7" and result["status"] == "DRAFT" and result["revision"]
    args = connection.request.call_args
    assert (
        args.args[0] == "POST" and "isDraft=true" in args.args[1] and "publish" not in args.args[1]
    )
    assert json.loads(args.kwargs["body"]) == {
        "title": "Test",
        "content": "<p>Hello</p>",
        "labels": ["A"],
    }
    monkeypatch.setattr(server, "_runtime_client", None)
    assert server.create_draft(**CREATE)["id"] == "7"
    with pytest.raises(SafeBloggerError, match="CONFLICT"):
        server.create_draft(**(CREATE | {"title": "changed"}))
    connection.request.assert_called_once()
    journal = next(settings.google_token_file.parent.glob("*draft*json"))
    assert journal.stat().st_mode & 0o777 == 0o600
    assert all(x not in journal.read_text() for x in ("Hello", "synthetic-token", "request-1"))


@pytest.mark.parametrize("failure", ["timeout", "wrong_blog", "server_error"])
def test_no_replay_after_unknown(context, failure):
    connection = context[2]
    reply = connection.getresponse.return_value
    if failure == "timeout":
        connection.request.side_effect = TimeoutError("marker")
    elif failure == "wrong_blog":
        reply.read.return_value = json.dumps(DRAFT | {"blog": {"id": "99"}}).encode()
    else:
        reply.status = 503
    for _ in range(2):
        with pytest.raises(SafeBloggerError, match="OUTCOME_UNKNOWN"):
            server.create_draft(**CREATE)
    connection.request.assert_called_once()


def test_concurrent_create(context):
    def attempt(_):
        try:
            return server.create_draft(**CREATE)["id"]
        except SafeBloggerError as exc:
            return exc.code

    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(attempt, range(2)))
    assert "7" in results and set(results) <= {"7", "OUTCOME_UNKNOWN"}
    context[2].request.assert_called_once()


def test_patch_preparation_is_partial_and_revision_checked():
    from blogger_mcp_server.draft_content import edit_fields, label_fields

    revision = DRAFT["etag"]
    assert edit_fields(DRAFT, revision, {"title": " New "}) == {"title": "New"}
    assert edit_fields(DRAFT, revision, {"content_html": "<p>New</p>"}) == {"content": "<p>New</p>"}
    assert label_fields(DRAFT, revision, ["A", " B "], "add") == {"labels": ["A", "B"]}
    assert label_fields(DRAFT, revision, ["B"], "replace") == {"labels": ["B"]}
    assert label_fields(DRAFT, revision, [], "replace") == {"labels": []}
    for change in [{}, {"title": None}, {"publish": True}, {"status": "LIVE"}]:
        with pytest.raises(SafeBloggerError, match="INVALID_REQUEST"):
            edit_fields(DRAFT, revision, change)
    for changed in [DRAFT | {"status": "LIVE"}, DRAFT | {"etag": "new"}]:
        with pytest.raises(SafeBloggerError, match="CONFLICT"):
            edit_fields(changed, revision, {"title": "New"})
        with pytest.raises(SafeBloggerError, match="CONFLICT"):
            label_fields(changed, revision, ["B"], "add")


def test_changed_permission_before_insert(context):
    from blogger_mcp_server.drafts import DraftSession

    _, responses, connection = context
    session = DraftSession(*server._runtime())
    responses["role"] = ROLE | {"blog_user_info": ROLE["blog_user_info"] | {"userId": "456"}}
    with pytest.raises(SafeBloggerError, match="ACCESS_DENIED"):
        session.create("Test", "Content", "id", [])
    connection.request.assert_not_called()


@pytest.mark.asyncio
async def test_create_through_mcp_and_redaction(context, caplog, capsys):
    async with Client(server.mcp) as client:
        for changes in [
            {"content_html": "<script>secret-marker</script>"},
            {"labels": None},
            {"request_id": "bad id"},
        ]:
            result = await client.call_tool("create_draft", CREATE | changes, raise_on_error=False)
            assert result.is_error and "secret-marker" not in str(result.content)
        assert "secret-marker" not in caplog.text + capsys.readouterr().err
        context[2].request.assert_not_called()
        result = await client.call_tool("create_draft", CREATE)
        assert result.structured_content["id"] == "7"


def test_changed_grant_blocks_creation(context):
    settings, _, connection = context
    store = SecureTokenStore(settings.google_token_file)
    store.save(store.load() | {"granted_scopes": []})
    with pytest.raises(SafeBloggerError, match="REAUTHENTICATION_REQUIRED"):
        server.create_draft(**CREATE)
    connection.request.assert_not_called()


def test_actual_http_context_denies_even_with_stdio_settings(context, monkeypatch):
    monkeypatch.setattr(server, "get_http_request", lambda: object())
    with pytest.raises(SafeBloggerError, match="ACCESS_DENIED"):
        server.create_draft(**CREATE)
    context[2].request.assert_not_called()


def test_independent_creations_share_journal(context):
    settings, responses, connection = context
    assert server.create_draft(**CREATE)["id"] == "7"
    second = DRAFT | {"id": "8", "title": "Second"}
    responses["access"] = {
        "post": second,
        "post_user_info": ACCESS["post_user_info"] | {"postId": "8"},
    }
    connection.getresponse.return_value.read.return_value = json.dumps(second).encode()
    assert (
        server.create_draft(**(CREATE | {"request_id": "second", "title": "Second"}))["id"] == "8"
    )
    assert connection.request.call_count == 2
    data = json.loads(
        (settings.google_token_file.parent / ".blogger-draft-requests.json").read_text()
    )
    assert len(data) == 2 and all(set(record) == {"payload", "id"} for record in data.values())


@pytest.mark.asyncio
async def test_tunnel_approval_per_call(context, monkeypatch):
    _, _, connection = context
    from blogger_mcp_server.approval import Approval

    reasons = [Approval.EXPIRED, Approval.BUSY, Approval.MISMATCH]
    approve = Mock(side_effect=[*reasons, Approval.APPROVED])
    monkeypatch.setattr(server, "_approve_drafts", True)
    monkeypatch.setattr(server, "approve_draft", approve)
    async with Client(server.mcp) as client:
        assert "create_draft" in {tool.name for tool in await client.list_tools()}
        await client.call_tool("health_check", {})
        approve.assert_not_called()
        for tool, args in [
            ("list_drafts", {"max_results": 1}),
            ("get_draft", {"draft_id": "7"}),
            ("create_draft", CREATE),
        ]:
            result = await client.call_tool(tool, args, raise_on_error=False)
            assert result.is_error and "ACCESS_DENIED" in str(result.content)
            assert "local approval" in str(result.content)
            assert "45 seconds" in str(result.content)
            assert "quota" not in str(result.content)
            assert reasons[approve.call_count - 1].value in str(result.content)
            assert CREATE["content_html"] not in str(result.content)
        connection.request.assert_not_called()
        assert (await client.call_tool("create_draft", CREATE)).structured_content["id"] == "7"
        assert approve.call_count == 4
        connection.request.assert_called_once()


def test_complete_insert_confirms_creation_without_second_lookup(context):
    _, responses, connection = context
    del responses["access"]
    result = server.create_draft(**CREATE)
    assert result["id"] == "7" and result["status"] == "DRAFT"
    assert "content" not in result and "content_html" not in result
    responses["access"] = ACCESS | {"post": DRAFT | {"status": "LIVE"}}
    with pytest.raises(SafeBloggerError, match="NOT_FOUND"):
        server.create_draft(**CREATE)
    connection.request.assert_called_once()


def test_missing_status_uses_authorised_admin_view(context):
    _, responses, connection = context
    partial = {k: v for k, v in DRAFT.items() if k != "status"}
    connection.getresponse.return_value.read.return_value = json.dumps(partial).encode()
    responses["access"] = ACCESS | {"post": partial}
    responses["admin_post"] = DRAFT | {"etag": '"confirmed"'}
    for _ in range(2):
        result = server.create_draft(**CREATE)
        assert result["status"] == "DRAFT" and result["revision"] == '"confirmed"'
    assert server.list_drafts()["drafts"] == [result]
    assert server.get_draft("7")["content_html"] == DRAFT["content"]
    connection.request.assert_called_once()


@pytest.mark.parametrize(
    "change",
    [
        {"id": "999"},
        {"blog": {"id": "99"}},
        {"status": "LIVE"},
        {"status": "SCHEDULED"},
        {"status": None},
        {"trashed": True},
    ],
)
def test_invalid_confirmation_never_reinserts(context, change):
    _, responses, connection = context
    connection.getresponse.return_value.read.return_value = b'{"id":"7"}'
    responses["access"] = ACCESS | {"post": {"id": "7", "blog": {"id": "42"}}}
    responses["admin_post"] = DRAFT | change
    for _ in range(2):
        with pytest.raises(SafeBloggerError, match="OUTCOME_UNKNOWN"):
            server.create_draft(**CREATE)
    connection.request.assert_called_once()


@pytest.mark.parametrize("change", [{"trashed": True}, {"status": "LIVE"}, {"status": None}])
def test_conflicting_insert_cannot_be_overridden_by_read(context, change):
    connection = context[2]
    connection.getresponse.return_value.read.return_value = json.dumps(DRAFT | change).encode()
    with pytest.raises(SafeBloggerError, match="OUTCOME_UNKNOWN"):
        server.create_draft(**CREATE)
    connection.request.assert_called_once()


def test_missing_status_requires_access_before_admin_read(context):
    _, responses, _ = context
    responses["access"] = {
        "post": {"id": "7", "blog": {"id": "42"}},
        "post_user_info": ACCESS["post_user_info"] | {"hasEditAccess": False},
    }
    with pytest.raises(SafeBloggerError, match="NOT_FOUND"):
        server.get_draft("7")
