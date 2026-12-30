from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import SecretStr, ValidationError, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

LOOPBACK_HOSTS = {"127.0.0.1", "::1", "localhost"}


def blog_identity(url: str) -> tuple[str, int | None, str]:
    parsed = urlsplit(url)
    host = parsed.hostname
    if (
        parsed.scheme not in {"http", "https"}
        or not host
        or parsed.username is not None
        or "?" in url
        or "#" in url
        or "\\" in url
        or any(c.isspace() for c in url)
        or parsed.netloc.endswith(":")
        or parsed.port == 0
    ):
        raise ValueError("Invalid blog URL")
    if host != "::1":
        host = host.encode("idna").decode("ascii").lower()
        if len(host) > 253 or any(
            not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
            for label in host.split(".")
        ):
            raise ValueError("Invalid hostname")
    default_port = 443 if parsed.scheme == "https" else 80
    return host, None if parsed.port == default_port else parsed.port, parsed.path.rstrip("/")


def repository_root() -> Path | None:
    module = Path(__file__).resolve()
    if module.parent.parent.name == "src" and (module.parents[2] / "pyproject.toml").is_file():
        return module.parents[2]
    return None


class Settings(BaseSettings):
    blogger_blog_url: str
    blogger_auth_mode: Literal["api_key", "oauth"] = "api_key"
    blogger_api_key: SecretStr | None = None
    google_client_secrets_file: Path | None = None
    google_token_file: Path | None = None
    blogger_oauth_access: Literal["readonly", "readwrite"] = "readonly"
    blogger_enable_writes: bool = False
    blogger_enable_publish: bool = False
    mcp_transport: Literal["stdio", "http"] = "stdio"
    mcp_host: str = "127.0.0.1"
    mcp_port: int = 8000
    blogger_request_timeout_seconds: float = 30

    model_config = SettingsConfigDict(
        env_file=None,
        hide_input_in_errors=True,
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    @field_validator("google_client_secrets_file", "google_token_file", mode="before")
    @classmethod
    def blank_path(cls, value: object) -> object:
        return None if isinstance(value, str) and not value.strip() else value

    @field_validator("blogger_blog_url")
    @classmethod
    def validate_url(cls, value: str) -> str:
        try:
            blog_identity(value)
        except ValueError:
            raise ValueError("Invalid BLOGGER_BLOG_URL") from None
        return value

    @model_validator(mode="after")
    def validate_settings(self) -> Settings:
        if not 1 <= self.mcp_port <= 65535:
            raise ValueError("MCP_PORT must be between 1 and 65535")
        if not 0 < self.blogger_request_timeout_seconds <= 300:
            raise ValueError("BLOGGER_REQUEST_TIMEOUT_SECONDS must be between 1 and 300")

        if self.mcp_transport == "http" and self.mcp_host.lower() not in LOOPBACK_HOSTS:
            raise ValueError("MCP_HOST must be a loopback host for credentialed local HTTP")

        if self.blogger_auth_mode == "api_key":
            if self.blogger_api_key is None or not self.blogger_api_key.get_secret_value().strip():
                raise ValueError("BLOGGER_API_KEY is required in api_key mode")
            if self.blogger_enable_writes:
                raise ValueError("BLOGGER_ENABLE_WRITES cannot be enabled in api_key mode")
        else:
            if self.google_token_file is None:
                raise ValueError("GOOGLE_TOKEN_FILE is required in oauth mode")
            if self.blogger_oauth_access == "readonly" and self.blogger_enable_writes:
                raise ValueError("BLOGGER_ENABLE_WRITES cannot be enabled in readonly OAuth mode")

        if self.blogger_enable_publish:
            raise ValueError("BLOGGER_ENABLE_PUBLISH is unsupported in SPEC-01")

        return self


def find_default_dotenv() -> Path | None:
    explicit = os.getenv("BLOGGER_DOTENV_PATH")
    if explicit:
        return Path(explicit).expanduser()

    root = repository_root()
    return root / ".env" if root else None


def load_settings(dotenv_path: str | Path | None = None) -> Settings:
    try:
        env_file = (
            Path(dotenv_path).expanduser() if dotenv_path is not None else find_default_dotenv()
        )
        return Settings(_env_file=env_file)
    except ValidationError as exc:
        fields = []
        for item in exc.errors(include_input=False):
            if item["loc"]:
                fields.append(str(item["loc"][-1]).upper())
            else:
                # Model validators start their static messages with the setting name.
                name = item["msg"].removeprefix("Value error, ").split()[0]
                if name.lower() in Settings.model_fields:
                    fields.append(name)
        raise ValueError(
            "CONFIGURATION_ERROR: Check " + ", ".join(fields or ["settings"])
        ) from None
    except (OSError, RuntimeError, UnicodeError):
        raise ValueError("CONFIGURATION_ERROR: Check BLOGGER_DOTENV_PATH") from None
