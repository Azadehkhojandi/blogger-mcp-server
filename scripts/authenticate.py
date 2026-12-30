from __future__ import annotations

import sys
from functools import partial

from google_auth_oauthlib.flow import InstalledAppFlow

from blogger_mcp_server.auth import SecureTokenStore, required_scopes, verified_payload
from blogger_mcp_server.config import load_settings
from blogger_mcp_server.errors import SafeBloggerError, protect_diagnostics


def main() -> int:
    protect_diagnostics()
    try:
        settings = load_settings()
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2

    if settings.blogger_auth_mode != "oauth":
        print(
            "CONFIGURATION_ERROR: Set BLOGGER_AUTH_MODE=oauth before authentication.",
            file=sys.stderr,
        )
        return 2
    if settings.google_client_secrets_file is None:
        print("CONFIGURATION_ERROR: Set GOOGLE_CLIENT_SECRETS_FILE.", file=sys.stderr)
        return 2
    if settings.google_token_file is None:
        print("CONFIGURATION_ERROR: Set GOOGLE_TOKEN_FILE.", file=sys.stderr)
        return 2

    required = required_scopes(settings.blogger_oauth_access)
    try:
        client = SecureTokenStore(settings.google_client_secrets_file)
        store = SecureTokenStore(settings.google_token_file)
        config = client.load()
        installed = config.get("installed")
        if (
            not isinstance(installed, dict)
            or client.path.resolve() == store.path.resolve()
            or installed.get("auth_uri")
            not in {
                "https://accounts.google.com/o/oauth2/auth",
                "https://accounts.google.com/o/oauth2/v2/auth",
            }
            or installed.get("token_uri") != "https://oauth2.googleapis.com/token"
        ):
            raise ValueError
        store.check(create=True)
        flow = InstalledAppFlow.from_client_config(
            {"installed": installed},
            scopes=required,
            autogenerate_code_verifier=True,
        )
    except (SafeBloggerError, OSError, ValueError, KeyError, TypeError):
        print(
            "CONFIGURATION_ERROR: Check GOOGLE_CLIENT_SECRETS_FILE, GOOGLE_TOKEN_FILE and permissions.",
            file=sys.stderr,
        )
        return 2

    try:
        # run_local_server's timeout covers only the callback, not the token exchange.
        flow.fetch_token = partial(
            flow.fetch_token, timeout=settings.blogger_request_timeout_seconds
        )
        credentials = flow.run_local_server(
            host="127.0.0.1",
            port=0,
            open_browser=True,
            timeout_seconds=300,
            authorization_prompt_message=None,
            access_type="offline",
            prompt="consent",
        )
    except (KeyboardInterrupt, SystemExit):
        print("AUTHENTICATION_CANCELLED: Consent was cancelled or interrupted.", file=sys.stderr)
        return 130
    except Exception:  # noqa: BLE001 - consent failures are intentionally redacted
        print(
            "AUTHENTICATION_REQUIRED: OAuth consent could not be completed. Try again.",
            file=sys.stderr,
        )
        return 1

    if not credentials.refresh_token:
        print(
            "REAUTHENTICATION_REQUIRED: Google did not provide a refresh token. Revoke prior access and authenticate again.",
            file=sys.stderr,
        )
        return 1

    try:
        payload = verified_payload(credentials, required)
    except SafeBloggerError:
        print(
            "REAUTHENTICATION_REQUIRED: Check the granted scope and authenticate again.",
            file=sys.stderr,
        )
        return 1

    try:
        store.save(payload)
    except (SafeBloggerError, OSError):
        print("CONFIGURATION_ERROR: The OAuth token could not be stored securely.", file=sys.stderr)
        return 1

    print("OAuth authentication completed and credentials stored securely.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
