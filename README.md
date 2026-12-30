# Blogger MCP Server

A secure Python/Model Context Protocol server for Google Blogger, built with FastMCP and Google Blogger API v3. The current foundation provides public reads with a Google API key and authenticated reads with Google OAuth 2.0.

## Current capabilities

- Public read-only Blogger access through an API key
- Optional OAuth read-only or read/write credential loading
- Local OAuth desktop consent flow
- Secure local token persistence with restrictive POSIX permissions
- OAuth scope and token refresh verification
- Configured blog resolution and blog-ID boundary enforcement
- `health_check`, `get_blog`, and bounded `list_posts` MCP tools
- Safe structured error codes and redacted HTTP error handling
- Local stdio and loopback-only Streamable HTTP transports

No draft, delete, publishing, scheduling, or remote MCP authentication features are implemented. OAuth read/write scope is loaded for future tools only; it does not expose mutation tools.

## Requirements

- Python 3.12+
- `uv`
- A Google Cloud project with Blogger API v3 enabled
- A public Blogger URL for API-key mode
- Optional Google desktop OAuth client credentials for OAuth mode

## API-key quick start

```bash
uv sync
cp .env.example .env
```

Create your own API key in Google Cloud Console under APIs & Services → Credentials. Restrict the key to Blogger API v3. Set the following values in your local `.env`:

```dotenv
BLOGGER_BLOG_URL=https://example.blogspot.com/
BLOGGER_AUTH_MODE=api_key
BLOGGER_API_KEY=your_api_key
MCP_TRANSPORT=stdio
```

Start the server:

```bash
uv run blogger-mcp-server
```

For stdio MCP clients:

```json
{
  "command": "uv",
  "args": ["run", "blogger-mcp-server"],
  "cwd": "/absolute/path/to/blogger-mcp-server"
}
```

## OAuth setup

1. Enable Blogger API v3 in Google Cloud Console.
2. Configure the OAuth consent screen and add test users when the app is in testing mode.
3. Create a Desktop app OAuth client.
4. Put the downloaded client JSON in a dedicated directory outside the checkout. Use a local POSIX filesystem with directory locking. Set the directory to mode 0700 and the file to mode 0600, both owned by your account.
5. Choose a separate token filename in that directory. Use absolute paths. Existing files with unsafe permissions, symlinks and hard-linked files are rejected. OAuth storage requires POSIX support. Permissions do not encrypt the files. OS keychain and cloud secret storage are not implemented.

Example read-only OAuth configuration:

```dotenv
BLOGGER_BLOG_URL=https://example.blogspot.com/
BLOGGER_AUTH_MODE=oauth
GOOGLE_CLIENT_SECRETS_FILE=/approved/protected/path/client.json
GOOGLE_TOKEN_FILE=/approved/protected/path/token.json
BLOGGER_OAUTH_ACCESS=readonly
BLOGGER_ENABLE_WRITES=false
BLOGGER_ENABLE_PUBLISH=false
MCP_TRANSPORT=stdio
```

Authenticate:

```bash
uv run python scripts/authenticate.py
```

The command starts Google's installed-app consent flow on an available loopback port. It requests only the configured scope:

- `readonly`: `https://www.googleapis.com/auth/blogger.readonly`
- `readwrite`: `https://www.googleapis.com/auth/blogger`

The full Blogger scope grants broad access. The server exposes only reads, even with write opt-in. Public visibility establishes no write permission.

### Token lifecycle

- Consent uses state and PKCE. Complete it in the browser within five minutes. The server never opens the consent flow.
- The server checks the saved grant on each read. It refreshes credentials within five minutes of expiry under a directory lock and atomically replaces the token file. A missing or mismatched grant fails closed.
- Run `uv run python scripts/authenticate.py` again after changing scope, after revocation, or to replace an older token file without verified grant metadata. Use a separate file for each access mode. If Google returns broader permissions or no refresh token, revoke the old grant before retrying.
- To disconnect, stop the server, remove the app's access in [Google Account connections](https://myaccount.google.com/connections), then delete the configured token file. Deleting the file alone leaves Google's grant active.
- External apps in Testing need listed test users. [Google's refresh token rules](https://developers.google.com/identity/protocols/oauth2#expiration) give these Blogger grants a seven-day refresh token lifetime. Wider distribution may require [OAuth verification](https://developers.google.com/identity/protocols/oauth2/production-readiness/sensitive-scope-verification).

## Configuration

Environment variables override `.env` values. Runtime environment variables use the same names shown in `.env.example`.

| Setting | Default | Purpose |
|---|---:|---|
| `BLOGGER_BLOG_URL` | required | Absolute blog URL used by Blogger API |
| `BLOGGER_AUTH_MODE` | `api_key` | `api_key` or `oauth` |
| `BLOGGER_API_KEY` | none | Required in API-key mode |
| `GOOGLE_CLIENT_SECRETS_FILE` | none | Desktop OAuth client JSON path |
| `GOOGLE_TOKEN_FILE` | none | Required OAuth token storage path |
| `BLOGGER_OAUTH_ACCESS` | `readonly` | OAuth scope mode |
| `BLOGGER_ENABLE_WRITES` | `false` | Must remain false for API-key and readonly modes |
| `BLOGGER_ENABLE_PUBLISH` | `false` | Unsupported and rejected in this release |
| `MCP_TRANSPORT` | `stdio` | `stdio` or `http` |
| `MCP_HOST` | `127.0.0.1` | HTTP loopback host only |
| `MCP_PORT` | `8000` | HTTP port |
| `BLOGGER_REQUEST_TIMEOUT_SECONDS` | `30` | Positive bounded request timeout |

A source checkout defaults to its repository-root `.env` regardless of the working directory. Set `BLOGGER_DOTENV_PATH` to override it. Installed packages use environment variables or that explicit path.

Set `BLOGGER_BLOG_URL` to the Blogspot address or custom domain, preferably over HTTPS. If `blogs.getByUrl` returns a different hostname, the server calls [Blogger blogs.get](https://developers.google.com/blogger/docs/3.0/reference/blogs/get) to confirm the blog ID and canonical URL. Both tools accept the alias when those checks pass. If verification fails or the path or non-default port differs, check the configured address against Blogger's publishing settings. Post listing uses the verified ID and requests only live summaries.

The timeout applies to Blogger requests, consent token exchange and refresh. It must be positive and at most 300 seconds.

## MCP tools

| Tool | Input | Result |
|---|---|---|
| `health_check` | none | Server status without credentials or account data |
| `get_blog` | none | Configured blog ID, name, URL, and description |
| `list_posts` | `max_results`, 1–50; default 10 | Published post summaries and next-page token |

## Transport

To use local Streamable HTTP:

```dotenv
MCP_TRANSPORT=http
MCP_HOST=127.0.0.1
MCP_PORT=8000
```

```bash
uv run blogger-mcp-server
```

HTTP is restricted to loopback hosts by configuration. OAuth credentials do not authenticate MCP clients; this trust boundary is intentional for a local foundation and must be addressed before remote deployment.

## MCP Inspector

Run Inspector v2 from the repository root with `MCP_TRANSPORT=stdio` in your local `.env`. The following command uses a temporary Node 24 runtime.

```bash
npx --package=node@24 --package=@modelcontextprotocol/inspector@latest mcp-inspector --web
```

In the web UI, add a stdio server with command `uv`, arguments `run` and `blogger-mcp-server`, and the repository root as the working directory. Connect and call `health_check` first. Keep Blogger credentials in your local configuration.

To verify tool discovery directly in the terminal, run

```bash
npx --package=node@24 --package=@modelcontextprotocol/inspector@latest mcp-inspector --cli --method tools/list uv run blogger-mcp-server
```

## Development

```bash
make install
make -k check
```

Run `make -k check` to check the lockfile, linting, formatting, types and tests even if one step fails. Use `make test` for tests alone.

Tests use synthetic values and temporary files. They do not start Google consent or call a live blog.

## Security

- Never commit `.env`, OAuth client JSON, refresh/access tokens, or personal blog fixtures.
- Restrict API keys to Blogger API v3.
- OAuth token directories are restricted to owner-only POSIX permissions where supported.
- Symlinks and unsafe token files are rejected.
- Token refresh preserves existing refresh tokens and does not overwrite one with an empty value.
- Raw Google exceptions, upstream bodies, URLs, headers, token values, and private content are not returned or logged.
- Retrieved content is untrusted input and is never interpreted as instructions.
- Rotate any credential that is exposed and revoke it in Google before replacing it.

## Repository layout

```text
src/blogger_mcp_server/
  server.py
  config.py
  auth.py
  blogger_client.py
  errors.py
scripts/
  authenticate.py
tests/
spec/spec-01-foundation.md
```

## Project status

SPEC-01 remains a draft with offline regression coverage. Live `get_blog` checks succeeded with an API key and read-only OAuth. Live read/write consent and token refresh remain unverified. Before publishing publicly, check the ignore rules and Git history for secrets and confirm that any exposed credentials have been revoked.

The next specification will add search, post retrieval, and pagination tools without adding writes.

## License

This project is licensed under the [MIT License](LICENSE).
