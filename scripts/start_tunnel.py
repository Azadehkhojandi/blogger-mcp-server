"""Run the local Blogger tools through a private OpenAI Secure MCP Tunnel."""

import argparse
import getpass
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import warnings
from pathlib import Path

from blogger_mcp_server.auth import ApiKeyProvider, OAuthProvider
from blogger_mcp_server.blogger_client import BloggerClient
from blogger_mcp_server.config import Settings, load_settings
from blogger_mcp_server.content import invalid, post_path, summary, timestamp, validate_page
from blogger_mcp_server.errors import SafeBloggerError, safe_error


class TunnelError(Exception):
    """A diagnostic safe to show in the terminal."""


class DemoClient(BloggerClient):
    def get_blog(self, configured_url: str) -> dict[str, object]:
        return {
            "id": "42",
            "name": "Sample garden",
            "url": configured_url,
            "description": "Offline test for ChatGPT",
        }

    def get_post(self, configured_url: str, post_id: str) -> dict[str, object]:
        if post_id != "7":
            raise safe_error("NOT_FOUND")
        return {
            "id": "7",
            "title": "Growing thyme",
            "url": configured_url + "thyme",
            "published": "2026-01-01T00:00:00Z",
            "labels": ["Herbs"],
            "updated": None,
            "author": "Demo",
            "content_html": "<p>Plant thyme in full sun.</p>",
        }

    def get_post_by_url(self, configured_url: str, url: str) -> dict[str, object]:
        if post_path(url, configured_url, configured_url) != "/thyme":
            raise safe_error("NOT_FOUND")
        return self.get_post(configured_url, "7")

    def list_posts(
        self,
        configured_url: str,
        max_results: int = 10,
        page_token: str | None = None,
        labels: list[str] | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> dict[str, object]:
        validate_page(max_results, page_token)
        post = summary(self.get_post(configured_url, "7"))
        date = timestamp(str(post["published"]))
        skip = (
            page_token
            or (labels and set(labels) != {"Herbs"})
            or (start_date and timestamp(start_date) > date)
            or (end_date and timestamp(end_date) < date)
        )
        return {"posts": [] if skip else [post], "next_page_token": None}

    def search_posts(
        self, configured_url: str, query: str, max_results: int = 10
    ) -> dict[str, object]:
        validate_page(max_results, None)
        if not query.strip():
            raise invalid("query")
        post = self.get_post(configured_url, "7")
        return {
            "posts": [summary(post)] if query.lower() in str(post).lower() else [],
            "truncated": False,
            "has_more": False,
        }


def serve_demo() -> None:
    from blogger_mcp_server.server import configure, mcp

    settings = Settings(blogger_blog_url="https://example.org/", blogger_api_key="synthetic")
    configure(settings, DemoClient(ApiKeyProvider("synthetic"), 1))
    mcp.run(transport="stdio", show_banner=False)


def live_settings(*, drafts: bool = False) -> Settings:
    access = "readwrite" if drafts else "readonly"
    try:
        settings = load_settings()
    except ValueError as exc:
        raise TunnelError(str(exc)) from None
    if (
        settings.blogger_auth_mode != "oauth"
        or settings.blogger_oauth_access != access
        or settings.blogger_enable_writes != drafts
        or settings.blogger_enable_publish
        or settings.mcp_transport != "stdio"
    ):
        raise TunnelError(
            f"Use OAuth {access} with stdio, BLOGGER_ENABLE_WRITES={str(drafts).lower()} "
            "and publishing disabled."
        )
    try:
        OAuthProvider(settings).load_verified_token()
    except SafeBloggerError:
        raise TunnelError(
            f"Check GOOGLE_TOKEN_FILE and permissions. Authenticate with {access} access."
        ) from None
    return settings


def write_launcher(directory: Path, settings: Settings | None) -> Path:
    # The client splits its command into words. A private executable handles paths
    # containing spaces and drops the runtime key before starting Python.
    launcher = directory / "serve"
    command = ["/usr/bin/env", "-i", sys.executable]
    if settings is None:
        command.extend([str(Path(__file__).resolve()), "--serve-demo"])
    else:
        assert settings.google_token_file is not None
        command[2:2] = [
            f"BLOGGER_DOTENV_PATH={os.devnull}",
            f"BLOGGER_BLOG_URL={settings.blogger_blog_url}",
            f"GOOGLE_TOKEN_FILE={settings.google_token_file.expanduser().absolute()}",
            f"BLOGGER_REQUEST_TIMEOUT_SECONDS={settings.blogger_request_timeout_seconds}",
            "BLOGGER_AUTH_MODE=oauth",
            f"BLOGGER_OAUTH_ACCESS={settings.blogger_oauth_access}",
            f"BLOGGER_ENABLE_WRITES={str(settings.blogger_enable_writes).lower()}",
            "BLOGGER_ENABLE_PUBLISH=false",
            "MCP_TRANSPORT=stdio",
        ]
        command.extend(["-m", "blogger_mcp_server.server"])
        if settings.blogger_enable_writes:
            command.append("--approve-drafts")
    launcher.write_text("#!/bin/sh\nexec " + shlex.join(command) + "\n", encoding="utf-8")
    launcher.chmod(0o700)
    return launcher


def runtime_key() -> str:
    key = os.environ.get("CONTROL_PLANE_API_KEY", "").strip()
    if not key:
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            try:
                key = getpass.getpass("Tunnel runtime API key (hidden): ").strip()
            except getpass.GetPassWarning:
                raise TunnelError(
                    "Use a terminal with hidden input or CONTROL_PLANE_API_KEY."
                ) from None
    if not key:
        raise TunnelError("A tunnel runtime API key is required.")
    return key


def launch(*, demo: bool, check: bool, drafts: bool = False) -> None:
    client = shutil.which(os.environ.get("TUNNEL_CLIENT", "tunnel-client"))
    if not client:
        raise TunnelError("Install tunnel-client on PATH or set TUNNEL_CLIENT to its executable.")
    settings = None if demo else live_settings(drafts=drafts)
    tunnel_id = (os.environ.get("OPENAI_TUNNEL_ID") or input("OpenAI tunnel ID: ")).strip()
    if not re.fullmatch(r"tunnel_[A-Za-z0-9_-]+", tunnel_id):
        raise TunnelError("Check OPENAI_TUNNEL_ID. Expected a tunnel_ identifier.")
    env = {k: os.environ[k] for k in ("HOME", "PATH", "LANG") if k in os.environ}
    profile = "blogger-demo" if demo else "blogger-readonly"
    if drafts:
        profile = "blogger-drafts"
        print("Owner-only session. Review each draft request in this terminal.", flush=True)
    with tempfile.TemporaryDirectory(prefix="blogger-tunnel-") as tmp:
        launcher = write_launcher(Path(tmp), settings)
        flags = ["--profile-dir", tmp, "--profile", profile]
        stage = "init"
        try:
            subprocess.run(
                [
                    client,
                    stage,
                    *flags,
                    "--tunnel-id",
                    tunnel_id,
                    "--mcp-command",
                    str(launcher),
                    "--health-listen-addr",
                    "127.0.0.1:0",
                ],
                env=env,
                check=True,
                timeout=30,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            env["CONTROL_PLANE_API_KEY"] = runtime_key()
            stage = "doctor"
            subprocess.run(
                [client, stage, *flags],
                env=env,
                check=True,
                timeout=60,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            print(f"{profile} configuration passed.", flush=True)
            if check:
                return
            stage = "run"
            print(
                "Starting tunnel. Check connection in ChatGPT. Ctrl+C stops the client.", flush=True
            )
            subprocess.run([client, stage, *flags, "--log.level", "warn"], env=env, check=True)
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
            raise TunnelError(
                f"tunnel-client {stage} failed. Check client version, tunnel ID, key and access."
            ) from None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--check", action="store_true", help="validate without starting a tunnel")
    modes.add_argument("--drafts", action="store_true", help="require local draft approval")
    modes.add_argument("--demo", action="store_true", help="use only synthetic Blogger data")
    modes.add_argument("--serve-demo", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    try:
        if args.serve_demo:
            serve_demo()
        else:
            launch(demo=args.demo, check=args.check, drafts=args.drafts)
    except TunnelError as exc:
        print(exc, file=sys.stderr)
        return 1
    except (OSError, EOFError):
        print(
            "Check terminal input, tunnel-client and temporary directory access.", file=sys.stderr
        )
        return 1
    except KeyboardInterrupt:
        return 130
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
