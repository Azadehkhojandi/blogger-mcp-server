from __future__ import annotations

import sys
from collections.abc import Callable

from fastmcp import FastMCP

from .auth import build_auth_provider
from .blogger_client import BloggerClient
from .config import Settings, load_settings
from .errors import SafeBloggerError, protect_diagnostics, safe_error

mcp = FastMCP("Blogger MCP Server")
_runtime_settings: Settings | None = None
_runtime_client: BloggerClient | None = None


def _tool_result[T](operation: Callable[[], T]) -> T:
    try:
        return operation()
    except SafeBloggerError:
        raise
    except Exception:  # noqa: BLE001 - security boundary; never expose internal exceptions
        raise safe_error("INTERNAL_ERROR") from None


def configure(settings: Settings, client: BloggerClient | None = None) -> None:
    global _runtime_settings, _runtime_client
    _runtime_settings = settings
    _runtime_client = client


def _runtime() -> tuple[Settings, BloggerClient]:
    global _runtime_settings, _runtime_client
    if _runtime_settings is None:
        try:
            _runtime_settings = load_settings()
        except (ValueError, SafeBloggerError):
            raise safe_error("CONFIGURATION_ERROR") from None

    if _runtime_client is None:
        try:
            provider = build_auth_provider(_runtime_settings)
            _runtime_client = BloggerClient(
                provider=provider,
                timeout_seconds=_runtime_settings.blogger_request_timeout_seconds,
            )
        except SafeBloggerError:
            raise
        except Exception:  # noqa: BLE001 - initialization is fail-closed
            raise safe_error("CONFIGURATION_ERROR") from None

    return _runtime_settings, _runtime_client


@mcp.tool
def get_blog() -> dict[str, object]:
    """Retrieve information about the configured public or authorised blog."""

    def operation() -> dict[str, object]:
        settings, client = _runtime()
        return client.get_blog(settings.blogger_blog_url)

    return _tool_result(operation)


@mcp.tool
def list_posts(max_results: int = 10) -> dict[str, object]:
    """List published posts from the configured blog."""
    if not 1 <= max_results <= 50:
        raise ValueError("max_results must be between 1 and 50")

    def operation() -> dict[str, object]:
        settings, client = _runtime()
        return client.list_posts(settings.blogger_blog_url, max_results)

    return _tool_result(operation)


@mcp.tool
def health_check() -> dict[str, object]:
    """Check whether the Blogger MCP server is running."""
    return {
        "status": "healthy",
        "service": "blogger-mcp-server",
    }


def main() -> None:
    protect_diagnostics()
    try:
        settings = load_settings()
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        raise SystemExit(2) from None
    configure(settings)

    if settings.mcp_transport == "stdio":
        mcp.run(transport="stdio", show_banner=False)
    else:
        mcp.run(
            transport="http",
            host=settings.mcp_host,
            port=settings.mcp_port,
            show_banner=False,
        )


if __name__ == "__main__":
    main()
