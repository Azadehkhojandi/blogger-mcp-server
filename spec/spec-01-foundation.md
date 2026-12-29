# SPEC-01 — Project Foundation, Secure Configuration and Google OAuth

| Metadata | Value |
|---|---|
| ID | SPEC-01 |
| Status | Draft |
| Target | v0.1 foundation |
| Dependencies | None |
| Licence | MIT (proposed) |
| Supersedes | Foundation and OAuth requirements previously planned separately |

## 1. Objective

Establish a secure, reusable Python/FastMCP foundation for an open-source Google Blogger MCP server. Support public reads using an API key and authenticated Blogger access using Google OAuth 2.0, including the ability to obtain write-scoped credentials for future draft management. Preserve the project owner's hands-on learning through incremental, reviewable implementation.

The implementation MUST be independent of any specific blog, account, machine or AI client. No personal URLs, account identifiers, credentials or private content may be committed.

## 2. Scope

- Centralised, validated configuration and predictable startup.
- Separation of MCP transport, tools, Blogger client, authentication and error handling.
- Public API-key authentication and Google OAuth desktop consent flow.
- Secure local credential storage, refresh, scope verification and blog authorisation.
- Safe errors, bounded network calls and redacted diagnostics.
- Existing health and read-tool compatibility; initial automated tests and local documentation.

### Out of scope

New read/search/pagination tools (SPEC-02), draft CRUD, publishing, scheduling, deletion, remote MCP authentication, public tunnels, Docker implementation, cloud deployment, multi-tenancy, caching and agent orchestration. No LLM API key is required. OAuth write scope is preparation for future tools, not permission to implement or execute mutations in this specification.

## 3. Architecture

```mermaid
flowchart TD
    A[MCP client or Inspector] --> B[FastMCP server]
    B --> C[Tool validation and authorisation]
    C --> D[Blogger client]
    D --> E[Google Blogger API v3]
    F[Validated configuration] --> B
    F --> D
    F --> G[Authentication provider]
    H[Local authentication CLI] --> I[Google consent endpoint]
    H --> J[Secure token store]
    G --> J
    G --> D
    D --> K[Safe error mapping]
```

Use Python 3.12, uv, FastMCP, Pydantic Settings, google-api-python-client, google-auth, google-auth-oauthlib, pytest, Ruff and mypy. Review installed versions and commit uv.lock. Reuse existing working code; do not replace the application wholesale.

### Proposed repository layout

```text
blogger-mcp-server/
  src/blogger_mcp_server/
    __init__.py
    server.py
    config.py
    auth.py
    blogger_client.py
    errors.py
  scripts/
    authenticate.py
  tests/
    test_config.py
    test_auth.py
    test_blogger_client.py
    test_tools.py
    test_security.py
  spec/
    spec-01-foundation.md
  .env.example
  .gitignore
  .dockerignore
  pyproject.toml
  uv.lock
  README.md
  AGENTS.md
  LICENSE
```

Equivalent layouts are acceptable with owner approval. Configuration and authentication must be injectable for tests; importing modules must not trigger consent, network calls or secret-file reads.

## 4. Functional requirements — configuration

| ID | Requirement |
|---|---|
| CFG-01 | Centralise settings in config.py using Pydantic Settings. Load once at application startup or through an explicit factory. |
| CFG-02 | Runtime environment variables override dotenv values. Support an explicit dotenv path and a predictable repository-root development default; do not assume an installed package lives in a source checkout. |
| CFG-03 | Validate the configured blog URL: absolute HTTP(S), HTTPS preferred, valid hostname, no userinfo, query or fragment. Send it only to the fixed Google API endpoint; do not fetch arbitrary URLs. |
| CFG-04 | Use SecretStr for API keys and other inline secret values; unwrap only at the authentication boundary. Do not serialize settings into tool responses or logs. |
| CFG-05 | Validate mode-specific requirements, supported transports, port range, timeout and write flags. Missing or invalid settings fail with field names and safe actionable messages, never raw validation input. |
| CFG-06 | Preserve stdio and local Streamable HTTP operation where already supported. Default to stdio and loopback HTTP; protocol stdout must not contain diagnostics. |

### Configuration contract

Public `.env.example` must contain placeholders only:

```dotenv
BLOGGER_BLOG_URL=https://example.blogspot.com/
BLOGGER_AUTH_MODE=api_key
BLOGGER_API_KEY=
GOOGLE_CLIENT_SECRETS_FILE=
GOOGLE_TOKEN_FILE=
BLOGGER_OAUTH_ACCESS=readonly
BLOGGER_ENABLE_WRITES=false
BLOGGER_ENABLE_PUBLISH=false
MCP_TRANSPORT=stdio
MCP_HOST=127.0.0.1
MCP_PORT=8000
BLOGGER_REQUEST_TIMEOUT_SECONDS=30
```

| Setting | Contract |
|---|---|
| BLOGGER_AUTH_MODE | api_key or oauth; explicit selection, no silent fallback |
| BLOGGER_API_KEY | Required in api_key mode only |
| GOOGLE_CLIENT_SECRETS_FILE | Path to user-supplied desktop OAuth client JSON; required for local consent |
| GOOGLE_TOKEN_FILE | Path to secure token storage; required for OAuth runtime |
| BLOGGER_OAUTH_ACCESS | readonly or readwrite; default readonly |
| BLOGGER_ENABLE_WRITES | Default false; does not enable any mutation tool in SPEC-01 |
| BLOGGER_ENABLE_PUBLISH | Default false; true is unsupported and must be rejected in SPEC-01 |
| BLOGGER_REQUEST_TIMEOUT_SECONDS | Positive bounded timeout; default 30 seconds |

Reject write opt-in in API-key or readonly mode. Document all supported settings and their defaults. Never put actual paths or values in examples. Configuration errors must not print Pydantic raw input or credential paths.

## 5. Functional requirements — Google OAuth

### AUTH-01 — Authentication modes

| Mode | Credentials | Permitted capability |
|---|---|---|
| api_key | Restricted Google API key | Public reads only |
| oauth / readonly | Google user credentials | Authorised public/private reads |
| oauth / readwrite | Google user credentials | Read capability now; future draft mutations require separate tool policy and explicit write opt-in |

Use a bring-your-own-credentials model. Google Cloud setup documentation must explain enabling Blogger API v3, creating a desktop OAuth client, consent-screen configuration, test users and restricting API keys to Blogger API. No shared project credentials are distributed.

### AUTH-02 — Scope selection

Request only the scope selected by configuration:

- Read-only: `https://www.googleapis.com/auth/blogger.readonly`
- Read/write: `https://www.googleapis.com/auth/blogger`

The full Blogger scope is broad, not draft-only. Application-level controls must restrict future mutations. Verify actual granted scopes, not merely requested scopes or a local configuration flag. A scope change requiring additional permission must trigger explicit re-consent; do not silently elevate privileges. Do not reuse broader credentials in readonly mode without explicit policy approval; require appropriately scoped credentials instead.

### AUTH-03 — Local consent flow

Provide a documented command, proposed `uv run python scripts/authenticate.py`, using Google's supported installed-app flow with a loopback callback on an available port. Use library-supported state and PKCE protections where supported; request offline access for refresh. The user authenticates directly with Google and explicitly grants access. Do not collect passwords or manually copy authorization codes into logs. Handle denial, cancellation and missing refresh tokens with safe remediation guidance. Never start an interactive browser from an MCP tool or during normal server startup.

### AUTH-04 — Secure token storage

- Store client JSON and token files outside the repository by default or require an explicitly approved protected path.
- Restrict local directory permissions to owner-only (0700) and files to owner-only (0600) on supported POSIX systems. Reject unsafe token-file permissions and symlink targets; document platform limitations.
- Persist only necessary credential metadata; use atomic replacement with restrictive permissions and protect concurrent refresh/write operations. Never overwrite a valid refresh token with an empty one.
- Treat access tokens, refresh tokens and client secrets as sensitive. No token contents in stdout, logs, exceptions, fixtures, MCP responses or Git.
- Document that file permissions are not encryption at rest; OS keychain/encrypted storage and cloud secret providers are future options. Do not claim encrypted storage unless implemented.

### AUTH-05 — Token lifecycle

Load existing credentials without prompting. Refresh expired or near-expiry credentials using the Google Auth library; persist refreshed credentials securely. Handle missing, corrupt, revoked or insufficiently scoped credentials by failing closed with a safe re-authentication message. Do not retry invalid_grant indefinitely. Provide documented re-authentication and local token removal/revocation procedures. Explain Google testing-mode refresh-token expiry and consent/verification constraints; do not promise indefinite access.

### AUTH-06 — Blog boundary and authorisation

Resolve the configured URL through Blogger blogs.getByUrl and bind operations to the resulting blog ID. Handle custom-domain redirects or canonical URLs without accepting an unrelated blog; require explicit configuration correction when identity cannot be established. In OAuth mode, verify the configured blog is accessible using the authenticated account and relevant API response; public readability alone is not evidence of write permission. Before any future mutation, verify account role/permissions using supported Blogger APIs and enforce configured blog ID, granted scope, explicit write opt-in and tool-specific policy. Fail closed if permissions cannot be established. SPEC-01 exposes no mutation tools.

Google OAuth authorises the server to call Google; it does not authenticate MCP clients. Credentialed HTTP access must remain loopback-only in this specification. Do not expose private data through unauthenticated tunnels or public endpoints. Local processes are part of the local trust boundary.

## 6. Functional requirements — Blogger client and errors

| ID | Requirement |
|---|---|
| API-01 | Centralise construction of the Blogger v3 client and inject the selected authentication provider. Do not pass API keys in OAuth mode. |
| API-02 | Preserve existing get_blog/list_posts behaviour and health_check if present. Health checks must not reveal account details or credentials. New read tools belong to SPEC-02. |
| API-03 | Configure bounded request timeouts, including credential refresh where supported. No unbounded network waits. |
| API-04 | Centralise mapping of Google HttpError, auth failures, timeouts and transport failures to stable safe errors. |
| API-05 | Optional bounded retries for transient read failures only (429, selected 5xx and transport errors), with backoff/jitter and Retry-After where appropriate. No retries for permanent errors; no mutation retries. |

### Error contract

| Condition | Safe error code | User guidance |
|---|---|---|
| 400 | INVALID_REQUEST | Check tool inputs |
| 401 | AUTHENTICATION_REQUIRED | Authenticate again or check credentials |
| 403 | ACCESS_DENIED | Check permissions, scope or quota restrictions |
| 404 | NOT_FOUND | Check configured blog or post identifier |
| 429 | RATE_LIMITED | Retry later |
| 5xx | UPSTREAM_UNAVAILABLE | Blogger temporarily unavailable |
| Timeout | UPSTREAM_TIMEOUT | Retry later |
| Invalid configuration | CONFIGURATION_ERROR | Check named settings |
| Revoked/expired refresh credential | REAUTHENTICATION_REQUIRED | Run local authentication command |

Use safe structured error codes/messages and status metadata only. Do not return or log raw exceptions, upstream response bodies, full request URLs, headers, token payloads, private article content or personal filesystem paths. Suppressing exception chaining alone is insufficient; ensure framework and HTTP-library debug logs cannot leak secrets. Unexpected exceptions return a generic safe error. Diagnostics go to stderr for stdio.

## 7. Non-functional requirements and repository security

- Maintain typed, testable modules and minimal dependencies. No network or interactive side effects on import.
- Treat retrieved blog content as untrusted data, not agent instructions.
- Keep .env, OAuth client JSON, token files, logs and local credentials out of Git and Docker build contexts. Check tracked files and scan Git history before public push. Rotate exposed credentials immediately; history cleanup alone does not revoke them.
- Use synthetic fixtures only. No actual personal blog URLs, identifiers, private articles or credentials in public code or docs.
- Commit the lockfile, add or retain licence and document local setup. Enable available GitHub secret scanning/push protection. Full CI and container release work may follow in later specifications.
- No live writes, publishing, commits, pushes or deployments without owner approval.

## 8. Testing requirements

All default tests must run offline with synthetic credentials, mocked Google APIs and temporary token files. No real Google consent or live blog mutations in automated tests.

| Test area | Required scenarios |
|---|---|
| Configuration | Missing fields, invalid URL/port/mode, precedence, explicit dotenv path, different working directory, secret-safe errors |
| API-key mode | Correct client construction, no OAuth requirement, rejected write opt-in |
| OAuth consent | Correct scope, cancellation, missing refresh token, safe callback handling (mocked) |
| Token storage | Owner-only permissions, unsafe paths rejected, atomic persistence, refresh token preserved, malformed token handling |
| Token refresh | Valid token reuse, expired token refresh, revoked token, failed refresh, concurrent refresh behaviour |
| Authorisation | Scope mismatch, no silent escalation/fallback, wrong blog, public visibility not treated as write permission, no mutation tools |
| Error handling | All mapped HTTP statuses, timeouts, unexpected exceptions, bounded retry policy if enabled |
| Secret leakage | Synthetic secret markers absent from captured logs, stderr, tool responses and displayed errors |
| MCP | Discovery and invocation of existing tools using an in-process client or supported test harness; no write tools discoverable |

Run `uv sync`, `uv run pytest`, `uv run ruff check .`, `uv run ruff format --check .` and `uv run mypy src` where configured; configure missing quality tools as part of this specification. Report failures accurately.

## 9. Acceptance criteria

- [ ] AC-01: Settings are centralised and startup succeeds with valid mode-specific configuration; invalid settings fail safely.
- [ ] AC-02: Existing public read tools work through a restricted API key without OAuth credentials.
- [ ] AC-03: A user can complete documented local OAuth consent for readonly and readwrite modes independently.
- [ ] AC-04: OAuth credentials are stored outside the repository by default with restrictive permissions; refresh is verified by automated tests.
- [ ] AC-05: Missing, revoked and insufficiently scoped credentials fail closed with actionable, redacted errors.
- [ ] AC-06: The configured blog boundary is enforced and no mutation or publishing tools are exposed, even with write-scoped credentials.
- [ ] AC-07: All required error mappings and secret-leakage regression tests pass.
- [ ] AC-08: Existing MCP tools can be discovered and invoked through the documented local transport; credentialed HTTP remains loopback-only.
- [ ] AC-09: Automated tests, lint, formatting and type checks pass without real credentials.
- [ ] AC-10: Ignore rules, tracked files and Git history are checked for secrets before public push; any exposed key is revoked and replaced.
- [ ] AC-11: README and .env.example document actual supported settings, OAuth setup, token lifecycle and limitations.
- [ ] AC-12: With explicit owner approval, perform a local smoke test against a dedicated or owner-authorised blog using public reads and OAuth reads; verify no content changes. If not performed, report it as outstanding rather than claiming full verification.

## 10. Implementation sequence

1. Inspect existing source and tests without reading real secret values; identify gaps and propose changes.
2. Extract and validate configuration; protect repository and runtime secrets.
3. Extract Blogger client and safe error mapping; preserve existing read functionality.
4. Implement local OAuth consent and secure token storage.
5. Implement refresh, scope verification and blog boundary checks.
6. Add regression tests, quality checks and local setup documentation.
7. Review acceptance criteria and perform approved smoke tests; request owner review before changing status.

## 11. Open questions and future dependencies

- Confirm current repository structure, dependency versions and existing implementation before coding.
- Confirm whether the previously exposed API key has been revoked; do not inspect or reproduce it.
- Confirm the preferred external token storage location and whether OS keychain integration is desirable later.
- Confirm Google OAuth consent-screen status and testing-mode limitations during setup.
- SPEC-02 will build complete public/authenticated read tools on this foundation. Draft management will depend on verified OAuth write capability and a separate mutation policy. Remote deployment will require independent MCP authentication and cloud-compatible token storage.
- Preserve existing specification numbering; the previously proposed standalone SPEC-03 OAuth scope is now covered here. Do not renumber existing approved files without owner approval.

## 12. References

- https://gofastmcp.com/
- https://developers.google.com/blogger/docs/3.0/getting_started
- https://developers.google.com/identity/protocols/oauth2/native-app
- https://developers.google.com/identity/protocols/oauth2/scopes
- https://google-auth.readthedocs.io/
- https://modelcontextprotocol.io/

Implementation must verify version-specific library behaviour against installed dependencies and official documentation. This specification is a proposed design, not evidence that implementation or live authentication has been completed.
