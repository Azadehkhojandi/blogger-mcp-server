# Blogger MCP Server

A read-only Model Context Protocol (MCP) server for Google Blogger, built with Python and FastMCP. It exposes a small set of tools for checking server health, retrieving the configured blog, and listing published posts.

This is an MVP focused on local development and public Blogger data. It does not support OAuth, draft editing, or publishing yet.

## Requirements

- Python 3.12+
- [uv](https://docs.astral.sh/uv/)
- A Google Blogger API key
- A public Blogger blog URL

## Quick start

1. Install dependencies:

   ```bash
   uv sync
   ```

2. Create a local environment file:

   ```bash
   cp .env.example .env
   ```

3. Set the following values in `.env`:

   ```dotenv
   BLOGGER_BLOG_URL=https://example.blogspot.com
   BLOGGER_API_KEY=your_api_key
   ```

   Keep `.env` and real credentials out of version control. `.env` is ignored by Git.

4. Start the MCP server over stdio:

   ```bash
   uv run python src/blogger_mcp_server/server.py
   ```

The server is designed for an MCP client. Protocol messages use standard output, so diagnostics should not be written to standard output.

## MCP tools

| Tool | Input | Result |
|---|---|---|
| `health_check` | None | Service status and service name |
| `get_blog` | None | Blog ID, name, URL, and description |
| `list_posts` | `max_results` (default `10`, from `1` to `50`) | Published post summaries and a next-page token |

`list_posts` uses a blog boundary derived from `BLOGGER_BLOG_URL`. It requests published posts without fetched bodies.

## Testing with MCP Inspector

Use the MCP Inspector to discover and invoke the tools:

```bash
npx @modelcontextprotocol/inspector uv run python src/blogger_mcp_server/server.py
```

## MCP client configuration

For a stdio-based MCP client, configure the server command as:

```json
{
  "command": "uv",
  "args": [
    "run",
    "python",
    "src/blogger_mcp_server/server.py"
  ],
  "cwd": "/absolute/path/to/blogger-mcp-server"
}
```

Set `BLOGGER_BLOG_URL` and `BLOGGER_API_KEY` in the process environment or in the repository `.env` file.

## Google API setup

1. In Google Cloud Console, create or select a project.
2. Enable the Blogger API v3.
3. Create an API key.
4. Restrict the API key to the Blogger API and, where supported, restrict it to appropriate application constraints.
5. Use the public URL of the blog for `BLOGGER_BLOG_URL`.

No Google OAuth credentials are currently used.

## Development

Run the available quality checks:

```bash
uv run ruff check .
uv run mypy src
uv run pytest
```

The source is currently concentrated in:

- `src/blogger_mcp_server/server.py` — settings, Google Blogger client setup, MCP server, and tool implementations
- `src/blogger_mcp_server/__init__.py` — package entry point placeholder

## Security

- API keys and OAuth-related values must never be committed.
- The implementation returns status-based errors for common Google API failures and avoids exposing raw API error details.
- Public read-only access is the only supported mode in this MVP.
- Blog writes, OAuth, private draft access, and publishing are not implemented.
- Blog content returned by Blogger should be treated as untrusted data.

## Project status

The MVP implements `health_check`, `get_blog`, and `list_posts`. OAuth, private/draft operations, remote authentication, Docker packaging, and automated tests are future work described in `spec/spec-01-foundation.md`.
