import httplib2
import pytest
from google.auth.exceptions import RefreshError, TransportError
from googleapiclient.errors import HttpError

from blogger_mcp_server.auth import ApiKeyProvider
from blogger_mcp_server.blogger_client import BloggerClient
from blogger_mcp_server.errors import SafeBloggerError


class FakeRequest:
    def __init__(self, result=None, error=None):
        self.result = result
        self.error = error

    def execute(self):
        if self.error is not None:
            raise self.error
        return self.result


def http_error(status):
    response = httplib2.Response({"status": str(status), "retry-after": "0"})
    return HttpError(response, b'{"error":{"message":"synthetic"}}')


def client():
    return BloggerClient(ApiKeyProvider("synthetic-api-key"), timeout_seconds=1, max_retries=0)


@pytest.mark.parametrize(
    ("error", "code"),
    [
        (http_error(401), "AUTHENTICATION_REQUIRED"),
        (http_error(403), "ACCESS_DENIED"),
        (http_error(404), "NOT_FOUND"),
        (http_error(429), "RATE_LIMITED"),
        (http_error(503), "UPSTREAM_UNAVAILABLE"),
        (TimeoutError(), "UPSTREAM_TIMEOUT"),
        (RefreshError("synthetic refresh failure"), "REAUTHENTICATION_REQUIRED"),
        (TransportError("synthetic transport failure"), "UPSTREAM_UNAVAILABLE"),
        (httplib2.ServerNotFoundError("synthetic DNS failure"), "UPSTREAM_UNAVAILABLE"),
    ],
)
def test_execute_maps_external_failures(error, code):
    with pytest.raises(SafeBloggerError) as exc:
        client().execute(FakeRequest(error=error))
    assert exc.value.code == code


def test_execute_does_not_classify_programming_errors_as_upstream():
    with pytest.raises(KeyError):
        client().execute(FakeRequest(error=KeyError("synthetic programming defect")))


def test_negative_retry_limit_is_rejected():
    with pytest.raises(ValueError, match="max_retries"):
        BloggerClient(ApiKeyProvider("synthetic-api-key"), timeout_seconds=1, max_retries=-1)


def test_transient_failure_stops_after_two_retries(monkeypatch):
    delays = []
    monkeypatch.setattr("blogger_mcp_server.blogger_client.time.sleep", delays.append)
    blogger = BloggerClient(ApiKeyProvider("synthetic-api-key"), timeout_seconds=1)
    with pytest.raises(SafeBloggerError) as exc:
        blogger.execute(FakeRequest(error=http_error(503)))
    assert exc.value.code == "UPSTREAM_UNAVAILABLE"
    assert len(delays) == 2
