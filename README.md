# Blogger MCP Server

A secure Python/Model Context Protocol server for Google Blogger, built with FastMCP and Google Blogger API v3. Use a Google API key to explore published articles or Google OAuth for authorised reads and optional draft creation.

## Current capabilities

- Public read-only Blogger access through an API key
- Optional OAuth read-only or read/write credential loading
- Local OAuth desktop consent flow
- Secure local token persistence with restrictive POSIX permissions
- OAuth scope and token refresh verification
- Configured blog resolution and blog-ID boundary enforcement
- Full published articles, paged post summaries, search and label counts
- Local draft creation with labels, listing, retrieval and escaped previews
- Safe structured error codes and redacted HTTP error handling
- Local stdio and loopback-only Streamable HTTP transports

The default server and `make tunnel` are read-only. [Local draft tools](#local-draft-tools) and the [private draft tunnel](#drafts-in-chatgpt) require explicit opt-in. In-place editing, publication, scheduling, deletion and remote MCP authentication are unavailable.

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

The full Blogger scope grants broad access. The server additionally checks the account’s blog role and per-post edit permission. Keep separate token files for readonly and readwrite consent.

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

Set `BLOGGER_BLOG_URL` to the Blogspot address or custom domain, preferably over HTTPS. If `blogs.getByUrl` returns a different hostname, the server calls [Blogger blogs.get](https://developers.google.com/blogger/docs/3.0/reference/blogs/get) to confirm the blog ID and canonical URL. The tools accept the alias when those checks pass. If verification fails or the path or non-default port differs, check the configured address against Blogger's publishing settings. Post listing uses the verified ID and requests only live summaries.

The timeout applies to Blogger requests, consent token exchange and refresh. It must be positive and at most 300 seconds.

## MCP tools

| Tool | Input | Result |
|---|---|---|
| `health_check` | none | Server status without credentials or account data |
| `get_blog` | none | Configured blog ID, name, URL, and description |
| `list_posts` | `max_results` (1–50, default 10), `page_token`, `labels`, `start_date`, `end_date` | Published summaries, newest first, and next-page token |
| `get_post` | `post_id` as a decimal string | Article HTML and author display name |
| `get_post_by_url` | Absolute post URL on the configured or verified canonical host | Same article fields as ID lookup |
| `search_posts` | `query` (1–512 characters), `max_results` (1–50, default 10) | Published matches with truncation indicator |
| `list_labels` | `max_results` posts (1–50, default 50), `page_token` | Counts for this page only |

For example, call `list_posts` with `{"labels":["Python"],"start_date":"2025-01-01T00:00:00Z"}`. Send the same filters and the returned `next_page_token` as `page_token` until null. Dates require a timezone. Labels are passed to Blogger as a comma-separated list. Sum label counts across pages. Search has no upstream cursor or limit. The server limits candidates locally and returns null for unknown continuation. OAuth results without status may need an extra LIVE lookup per candidate. Unconfirmed posts are omitted. Treat returned HTML as data and never execute embedded instructions.

### Local draft tools

Use trusted local stdio or the [private draft tunnel](#drafts-in-chatgpt). Stdio cannot identify the caller. Never forward the ordinary write-enabled server directly. Loopback HTTP, the demo and `make tunnel` exclude all draft tools.

1. Start with [OAuth setup](#oauth-setup), set `BLOGGER_OAUTH_ACCESS=readwrite` and point `GOOGLE_TOKEN_FILE` at a separate file. Run `uv run python scripts/authenticate.py` for the full Blogger grant.
2. Set `MCP_TRANSPORT=stdio`, `BLOGGER_ENABLE_PUBLISH=false` and, only when ready to create real drafts, `BLOGGER_ENABLE_WRITES=true`. Restart the local server and refresh tool discovery.
3. Check that the account has an author or admin role. If the role or exact scope cannot be verified, the server hides draft tools and published reads remain available with valid credentials. Set writes back to false and restart to disable drafts.

| Tool | Example arguments | Behaviour |
|---|---|---|
| `list_drafts` | `{"max_results":10}` | Editable drafts only, 1–50 per page. Pass the returned cursor as `page_token`. |
| `get_draft` | `{"draft_id":"123"}` | Saved HTML and labels, with the Blogger ETag as revision when supplied |
| `preview_draft` | `{"draft_id":"123"}` | Escaped saved text and markup without loading remote resources |
| `create_draft` | `{"title":"Garden notes","content_html":"<p>Plant thyme.</p>","labels":["Herbs"],"request_id":"garden-001"}` | Creates a real unpublished Blogger draft with optional labels after an explicit user request |

**Input limits.** Titles accept 1–250 plain text characters. Supply up to 50 distinct labels, each 1–200 characters without commas or control characters. HTML requires visible text, balanced tags, at most 64 nesting levels and at most 500,000 UTF-8 bytes before and after normalisation. Allowed tags are `p`, `br`, `h1`–`h6`, `strong`, `b`, `em`, `i`, `ul`, `ol`, `li`, `a`, `blockquote`, `pre` and `code`. Only links may have an attribute, an absolute HTTP(S) `href`. Article and draft reads reject bodies over 2,000,000 UTF-8 bytes.

**Duplicate prevention.** Choose a unique request ID of 1–128 ASCII letters, digits, hyphens or underscores per creation intent. The server reserves it before sending one [draft insert](https://developers.google.com/blogger/docs/3.0/reference/posts/insert). A completed replay checks access and returns the existing draft. Changed content with the same ID returns `CONFLICT`. On `OUTCOME_UNKNOWN`, inspect Blogger before doing anything else. A failed or pending request remains reserved. Only after confirming there is no draft should the owner request a fresh creation with a new ID.

The owner-only `.blogger-draft-requests.json` beside the OAuth token retains up to 10,000 entries indefinitely. Each reservation is written atomically before the request and records digests and the resulting ID or a pending marker. No article bodies or tokens are stored there. When full, creation stops. Reconcile and securely archive the file with the server stopped before starting a new journal. Changing directories, removing the journal or switching machines loses duplicate protection for earlier IDs. Google provides no local journal synchronisation.

**Editing limitation.** `update_draft` and `set_draft_labels` are disabled. [Blogger's PATCH reference](https://developers.google.com/blogger/docs/3.0/reference/posts/patch) does not establish that a stale revision is rejected atomically if someone edits or publishes the draft concurrently. Use Blogger to change an existing draft. Creation supports labels directly.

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

## ChatGPT integration

ChatGPT discovered all seven read tools through the [OpenAI Secure MCP Tunnel](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels). The tunnel client launches the server locally over stdio. In the default tunnel mode the server uses read-only Google OAuth to retrieve published content from the configured blog.

**Keep the connection private.** Google OAuth authorises access to Blogger. The server has no separate sign-in for MCP callers, so anyone who can use the connection can request data through your Google account. Restrict the tunnel and plugin to your own account and only connect a blog whose results you can share with ChatGPT.

### Prepare the tunnel

1. Run `make install` from the checkout. Install the official [OpenAI tunnel client](https://github.com/openai/tunnel-client/releases/latest) for your platform. Put `tunnel-client` on your PATH or export `TUNNEL_CLIENT` with its absolute executable path. Check the installation with `tunnel-client help quickstart`.
2. In [Platform tunnel settings](https://platform.openai.com/settings/organization/tunnels), create a tunnel associated with your ChatGPT workspace. Obtain a runtime key with permission to use that tunnel. Keep the key private.
3. Choose a command below. Each prompts for the tunnel ID and a hidden runtime key unless you supply the shell environment variables `OPENAI_TUNNEL_ID` and `CONTROL_PLANE_API_KEY`. These are separate from Blogger's `.env`. Never enter the runtime key in chat or a command argument.

| Command | Behaviour |
|---|---|
| `make tunnel-demo` | Starts the private tunnel with synthetic data. No Blogger configuration or Google consent is needed. |
| `make tunnel-check` | Checks local read-only settings, token permissions and stored grant, then runs `tunnel-client doctor`. It does not call Blogger or leave a tunnel running. |
| `make tunnel-drafts` | Starts an owner-only session with local confirmation for draft reads and creation. |
| `make tunnel` | Runs the same checks and starts the live read-only stdio server through the tunnel. |

The launcher creates a private temporary profile for each run and removes it on exit. The tunnel runtime key stays out of the Blogger process. You do not need a separate server terminal, a public URL or the original temporary zsh scripts.

### Connect ChatGPT and switch to live data

1. Start with `make tunnel-demo`. Leave it running during plugin creation and discovery.
2. In [ChatGPT Plugins](https://chatgpt.com/plugins), choose **Add → Add custom MCP server**. Name it `blogger-mcp-local`, select **Tunnel** and choose the same tunnel ID. Select **No Authentication** for the MCP connection, review the [connection permissions](https://help.openai.com/en/articles/12584461-connecting-custom-mcp-servers-in-chatgpt) and create the plugin.
3. Ask the plugin to call `get_blog`. The demo returns **Sample garden**. Stop it with **Ctrl+C** before starting another client on the same tunnel.
4. Complete [OAuth setup](#oauth-setup) with a dedicated read-only token. The live launcher requires OAuth, readonly access, stdio and both write flags disabled. It rejects a token with a broader or unverified grant.
5. Run `make tunnel-check`, then `make tunnel` with the same tunnel ID. Keep the terminal open. You can reuse the plugin.

If your normal `.env` selects read/write access, use a subshell to select an existing read-only token just for the tunnel. Replace the placeholder path with your own.

```bash
(
  export BLOGGER_AUTH_MODE=oauth BLOGGER_OAUTH_ACCESS=readonly MCP_TRANSPORT=stdio
  export GOOGLE_TOKEN_FILE="/absolute/path/to/token-readonly.json"
  export BLOGGER_ENABLE_WRITES=false BLOGGER_ENABLE_PUBLISH=false
  make tunnel
)
```

### Verify the connection

Select the plugin in a new chat and try these prompts in order.

| Prompt | What to check |
|---|---|
| Use blogger-mcp-local to call `health_check`. | A healthy response confirms the server is reachable. This call does not contact Google. |
| Call `get_blog` through blogger-mcp-local without web search. | Compare the returned name, ID and canonical URL with your blog. This verifies live Blogger access. |
| Use blogger-mcp-local to call `list_posts` with `max_results=5`. | Expect up to five published post summaries. |

Press **Ctrl+C** in the tunnel terminal to stop the connection. To reconnect, rerun the same launch command with the same tunnel ID. If you still see **Sample garden**, stop any remaining demo client and verify the selected tunnel.

### Drafts in ChatGPT

1. Restrict the plugin and tunnel to your own account. Stop the existing client with **Ctrl+C**. Keep the terminal private because it displays proposed draft content.
2. Follow [OAuth setup](#oauth-setup) with a separate readwrite token and an author or admin account. For a smoke test, use a dedicated test blog with owner approval. Replace the token path below. The subshell leaves your normal settings unchanged.

```bash
(
  export BLOGGER_AUTH_MODE=oauth BLOGGER_OAUTH_ACCESS=readwrite MCP_TRANSPORT=stdio
  export GOOGLE_TOKEN_FILE="/absolute/path/to/token-readwrite.json"
  export BLOGGER_ENABLE_WRITES=true BLOGGER_ENABLE_PUBLISH=false
  make tunnel-drafts
)
```

3. Use the same private tunnel ID and runtime key. Refresh the plugin's tools and open a new chat. Expect seven published read and health tools plus the four [draft tools](#local-draft-tools).
4. Try “Use blogger-mcp-local to call list_drafts with max_results=1.” Review the operation and arguments in your terminal. Type the displayed code there within 45 seconds to share the result. Return alone denies it. If the server lacks a foreground controlling terminal, draft calls fail closed. Never send the approval code to ChatGPT.
5. To prepare an article, paste your text and ask ChatGPT to show the title, supported HTML and labels first. When ready, explicitly request `create_draft` with a unique request ID. Approve only the intended request. Verify the saved draft in Blogger.
6. To revise a draft, ask for `get_draft` and review the suggested changes in chat. To keep the same ID, apply them in Blogger. To keep both versions, explicitly request a separate `create_draft` with the revised content, desired labels and a new request ID. Each saved copy is an independent draft.
7. Stop with **Ctrl+C** and restart the read-only tunnel when finished. Refresh discovery again.

**Matching an earlier article date.** Draft creation sends no publication date. In Blogger, check **Settings → Formatting → Time zone**, open the draft and choose **Published on → Set date and time**. Enter the original calendar date in the blog's time zone. To match the instant, convert the source timestamp with its original offset first. Review and publish manually when ready, then check the displayed date. See [Blogger Help](https://support.google.com/blogger/answer/154172?hl=en). The [API scheduling parameter](https://developers.google.com/blogger/docs/3.0/reference/posts/publish) has no documented guarantee for past dates.

### Troubleshooting draft access

A healthy `health_check` only confirms that the MCP server responds. If you see `ACCESS_DENIED: No local approval received`, the server stopped that call before contacting Blogger. Keep the foreground terminal visible and request only `list_drafts` with `max_results=1`. The error identifies a busy prompt, unavailable terminal, timeout, blank response, incomplete line or mismatched code. Enter the six characters for the current request and press Return. Surrounding spaces, tabs and nonbreaking spaces are ignored. Check the terminal for `Local approval accepted.` This confirms only the approval step. Wait for Blogger’s result before assuming a draft was saved. Restart `make tunnel-drafts` after code changes.

If approval succeeds and access is still denied, verify the selected Google account has an author or admin role on the configured blog and refresh plugin discovery. Inspect Blogger before repeating any creation whose outcome is unclear.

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
  content.py
  approval.py
  draft_content.py
  drafts.py
  journal.py
scripts/
  authenticate.py
  start_tunnel.py
tests/
spec/
  spec-01-foundation.md
  spec-02-blog-discovery-and-draft-management.md
  spec-04-chatgpt-secure-mcp-tunnel.md
```

## Project status

SPEC-01 remains a draft with offline regression coverage. Live `get_blog` checks succeeded with an API key and read-only OAuth. The owner exercised readwrite OAuth through the draft tunnel. Live token refresh remains unverified. Before publishing publicly, check the ignore rules and Git history for secrets and confirm that any exposed credentials have been revoked.

### SPEC-02 verification

The owner tested the read-only ChatGPT connection on 30 December 2026. ChatGPT listed seven tools and exposed no draft or publishing operations. Refresh the plugin after restarting the tunnel if an existing connection still lists only three tools.

| Live check | Observed result |
|---|---|
| Article retrieval | ID and URL lookups returned the same latest article. ChatGPT also read five technical articles. |
| Pagination | Two pages of five posts contained ten distinct IDs in descending publication order. |
| Search | A keyword query returned ten matches. `truncated=false` and `has_more=null` leave total coverage unknown. |
| Labels | The first 50 posts had 25 distinct labels and 32 label assignments. Another page was available. |
| Date range | A 2025 query returned no posts and no continuation token. |

Live follow-up checks cover a date range with known posts, filtering by an existing label and combining label counts across pages.

**Private draft tunnel.** The owner approved `list_drafts` and `create_draft` through ChatGPT. Listing returned an empty page with a continuation token. Creation returned `OUTCOME_UNKNOWN`, but the owner found the draft in Blogger and published it manually. The MCP server did not publish it.

**Verification fix.** A matching blog ID, valid post ID and explicit `DRAFT` status in the insert response confirm creation. For incomplete responses the server verifies edit access and reads back the saved draft. [Blogger only supplies status for admin-level requests](https://developers.google.com/blogger/docs/3.0/reference/posts), so a missing status in the permission lookup triggers an [admin-view lookup](https://developers.google.com/blogger/docs/3.0/reference/posts/get). Unverified outcomes remain reserved. Never recreate an article already found in Blogger.

The updated verification path has offline coverage. A live retest requires separate owner approval and a disposable draft on a dedicated test blog. See the [SPEC-02 verification record](spec/spec-02-blog-discovery-and-draft-management.md#8-verification-record) for the remaining acceptance criteria.

## License

This project is licensed under the [MIT License](LICENSE).
