from __future__ import annotations

import logging
from dataclasses import dataclass


@dataclass
class SafeBloggerError(RuntimeError):
    code: str
    message: str

    def __str__(self) -> str:
        return f"{self.code}: {self.message}"


ERROR_MESSAGES = {
    "CONFLICT": "Reload the draft or reconcile the request ID.",
    "OUTCOME_UNKNOWN": "Inspect Blogger before any further attempt. Do not retry automatically.",
    "INVALID_REQUEST": "Check tool inputs.",
    "AUTHENTICATION_REQUIRED": "Authenticate again or check credentials.",
    "ACCESS_DENIED": "Check permissions, scope or quota restrictions.",
    "NOT_FOUND": "Check the configured blog or post identifier.",
    "RATE_LIMITED": "Retry later.",
    "UPSTREAM_UNAVAILABLE": "Blogger is temporarily unavailable.",
    "UPSTREAM_TIMEOUT": "The Blogger request timed out. Retry later.",
    "CONFIGURATION_ERROR": "Check the named configuration settings.",
    "REAUTHENTICATION_REQUIRED": "Run the local OAuth authentication command again.",
    "INTERNAL_ERROR": "An unexpected server error occurred.",
}


def safe_error(code: str) -> SafeBloggerError:
    return SafeBloggerError(code, ERROR_MESSAGES.get(code, "An unexpected Blogger error occurred."))


def map_http_status(status: int) -> SafeBloggerError:
    code_by_status = {
        400: "INVALID_REQUEST",
        401: "AUTHENTICATION_REQUIRED",
        403: "ACCESS_DENIED",
        404: "NOT_FOUND",
        429: "RATE_LIMITED",
    }
    if status >= 500:
        code = "UPSTREAM_UNAVAILABLE"
    else:
        code = code_by_status.get(status, "UPSTREAM_UNAVAILABLE")
    return safe_error(code)


def protect_diagnostics() -> None:
    # These libraries log request URIs, OAuth callbacks or token bodies.
    for name in (
        "googleapiclient.discovery",
        "googleapiclient.http",
        "google_auth_oauthlib.flow",
        "google.auth.transport.requests",
        "google.oauth2._client",
        "google_auth_httplib2",
        "requests_oauthlib.oauth2_session",
        "oauthlib.oauth2.rfc6749.clients.base",
        "urllib3.connectionpool",
        "mcp.server.lowlevel.server",
        "mcp.server.session",
        "mcp.shared.session",
        "fastmcp.server.server",
        "fastmcp.server.tools.tool",
    ):
        logging.getLogger(name).disabled = True
