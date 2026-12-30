from __future__ import annotations

import json
import os
import stat
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from datetime import UTC, datetime, timedelta
from functools import partial
from pathlib import Path
from typing import Protocol, cast

from google.auth.exceptions import RefreshError, TransportError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials

from .config import Settings, repository_root
from .errors import SafeBloggerError, protect_diagnostics, safe_error

READONLY_SCOPE = "https://www.googleapis.com/auth/blogger.readonly"
READWRITE_SCOPE = "https://www.googleapis.com/auth/blogger"


def required_scopes(access: str) -> list[str]:
    return [READONLY_SCOPE if access == "readonly" else READWRITE_SCOPE]


class RefreshableCredentials(Protocol):
    def refresh(self, request: object, /) -> None: ...

    def to_json(self) -> str: ...


class AuthenticationProvider(Protocol):
    def credentials(self) -> Credentials | None: ...


class ApiKeyProvider:
    def __init__(self, api_key: str) -> None:
        self.api_key = api_key

    def credentials(self) -> Credentials | None:
        return None


class PrivateJsonStore:
    def __init__(self, path: Path) -> None:
        try:
            self.path = path.expanduser().absolute()
        except (RuntimeError, OSError):
            raise safe_error("CONFIGURATION_ERROR") from None

    def check(self, *, create: bool = False) -> None:
        if os.name != "posix":
            raise safe_error("CONFIGURATION_ERROR")
        directory = self.path.parent
        try:
            root = repository_root()
            if (root and self.path.resolve().is_relative_to(root)) or directory.is_symlink():
                raise safe_error("CONFIGURATION_ERROR")
            if create:
                directory.mkdir(mode=0o700, parents=True, exist_ok=True)
            info = directory.lstat()
            if (
                not stat.S_ISDIR(info.st_mode)
                or info.st_uid != os.getuid()
                or stat.S_IMODE(info.st_mode) != 0o700
            ):
                raise safe_error("CONFIGURATION_ERROR")
            try:
                info = self.path.lstat()
            except FileNotFoundError:
                return
            if (
                not stat.S_ISREG(info.st_mode)
                or info.st_uid != os.getuid()
                or stat.S_IMODE(info.st_mode) != 0o600
                or info.st_nlink != 1
            ):
                raise safe_error("CONFIGURATION_ERROR")
        except FileNotFoundError:
            raise safe_error("REAUTHENTICATION_REQUIRED") from None
        except SafeBloggerError:
            raise
        except (OSError, ValueError, RuntimeError):
            raise safe_error("CONFIGURATION_ERROR") from None

    @contextmanager
    def locked(self, *, create: bool = False) -> Iterator[None]:
        self.check(create=create)
        import fcntl

        # The directory inode remains stable across atomic token replacements.
        try:
            fd = os.open(self.path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX)
                yield
            finally:
                os.close(fd)
        except OSError:
            raise safe_error("CONFIGURATION_ERROR") from None

    def load(self) -> dict[str, object]:
        self.check()
        try:
            with open(self.path, "r", encoding="utf-8", opener=_open_private) as handle:
                data = json.load(handle)
        except (OSError, ValueError, RecursionError):
            raise safe_error("REAUTHENTICATION_REQUIRED") from None
        if not isinstance(data, dict):
            raise safe_error("REAUTHENTICATION_REQUIRED")
        return cast(dict[str, object], data)

    def replace_locked(self, data: dict[str, object]) -> None:
        """Atomically replace private JSON while the caller holds the directory lock."""
        self.check()
        temp_name = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                delete=False,
                prefix=".blogger-token-",
                dir=self.path.parent,
            ) as handle:
                temp_name = handle.name
                os.fchmod(handle.fileno(), 0o600)
                json.dump(data, handle)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temp_name, self.path)
            directory = os.open(self.path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        except (OSError, TypeError, ValueError):
            if temp_name:
                with suppress(OSError):
                    os.unlink(temp_name)
            raise safe_error("CONFIGURATION_ERROR") from None


class SecureTokenStore(PrivateJsonStore):
    def save(self, data: dict[str, object]) -> None:
        with self.locked(create=True):
            self.save_locked(data)

    def save_locked(self, data: dict[str, object]) -> None:
        self.check()
        if not data.get("refresh_token") and self.path.exists():
            data = {**data, "refresh_token": self.load().get("refresh_token")}
        self.replace_locked(data)


def _open_private(path: str, flags: int) -> int:
    return os.open(path, flags | os.O_NOFOLLOW)


TOKEN_FIELDS = ("token", "refresh_token", "client_id", "client_secret", "expiry")


def validate_token_fields(data: dict[str, object]) -> None:
    for key in TOKEN_FIELDS:
        value = data.get(key)
        if not isinstance(value, str) or not value.strip():
            raise safe_error("REAUTHENTICATION_REQUIRED")


def verified_payload(credentials: Credentials, required: list[str]) -> dict[str, object]:
    if credentials.granted_scopes != required or not credentials.refresh_token:
        raise safe_error("REAUTHENTICATION_REQUIRED")
    serializable: RefreshableCredentials = credentials
    data = json.loads(serializable.to_json())
    validate_token_fields(data)
    return {
        **{key: data[key] for key in TOKEN_FIELDS},
        "scopes": required,
        "granted_scopes": required,
    }


class OAuthProvider:
    def __init__(self, settings: Settings) -> None:
        if settings.google_token_file is None:
            raise safe_error("CONFIGURATION_ERROR")
        self.settings = settings
        self.store = SecureTokenStore(settings.google_token_file)

    def credentials(self) -> Credentials:
        protect_diagnostics()
        with self.store.locked():
            return self._load_or_refresh()

    def load_verified_token(self) -> dict[str, object]:
        """Check stored grant and fields without refreshing or contacting Google."""
        data = self.store.load()
        required = required_scopes(self.settings.blogger_oauth_access)
        if data.get("granted_scopes") != required or data.get("scopes") != required:
            raise safe_error("REAUTHENTICATION_REQUIRED")
        validate_token_fields(data)
        info = {key: data[key] for key in TOKEN_FIELDS}
        info["scopes"] = required
        return info

    def _load_or_refresh(self) -> Credentials:
        info = self.load_verified_token()
        required = required_scopes(self.settings.blogger_oauth_access)
        try:
            credentials = cast(Credentials, Credentials.from_authorized_user_info(info))  # type: ignore[no-untyped-call]
            refresh_before = datetime.now(UTC).replace(tzinfo=None) + timedelta(minutes=5)
            if credentials.expiry and credentials.expiry > refresh_before:
                return credentials

            refreshable: RefreshableCredentials = credentials
            refreshable.refresh(
                partial(Request(), timeout=self.settings.blogger_request_timeout_seconds)
            )
            if not credentials.valid:
                raise safe_error("REAUTHENTICATION_REQUIRED")
            self.store.save_locked(verified_payload(credentials, required))
        except (RefreshError, KeyError, TypeError, ValueError, AttributeError):
            raise safe_error("REAUTHENTICATION_REQUIRED") from None
        except (TransportError, TimeoutError, OSError):
            raise safe_error("UPSTREAM_TIMEOUT") from None
        return credentials


def build_auth_provider(settings: Settings) -> ApiKeyProvider | OAuthProvider:
    if settings.blogger_auth_mode == "api_key":
        if settings.blogger_api_key is None:
            raise safe_error("CONFIGURATION_ERROR")
        return ApiKeyProvider(settings.blogger_api_key.get_secret_value())
    return OAuthProvider(settings)
