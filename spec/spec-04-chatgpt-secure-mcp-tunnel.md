# SPEC-04 — Private ChatGPT testing with OpenAI Secure MCP Tunnel

Status: Draft

Dependency: [SPEC-01](spec-01-foundation.md)

## Scope

Let a developer run the existing stdio tools through a private OpenAI Secure MCP Tunnel on a POSIX host. Keep ordinary Blogger startup independent of OpenAI. Exclude public endpoints, shared deployments, remote MCP authentication, new Blogger tools and mutations.

## Requirements

- `make tunnel` starts an authorised live session. Require stdio, OAuth, readonly access, disabled writes and publishing, and an owner-only token with exactly the verified Blogger read-only grant. Reuse SPEC-01 token storage, refresh and blog identity checks.
- `make tunnel-check` validates the live prerequisites and runs the tunnel client's doctor without starting a persistent tunnel. It must not contact Blogger or initiate consent.
- `make tunnel-demo` exposes the same tools with synthetic data, independent of local Google configuration.
- Find the official client on PATH or through an explicit executable path. Accept the tunnel ID and runtime key from the shell or prompt interactively with hidden key entry. Keep the key out of arguments, files, diagnostics and the Blogger process.
- Limit access to a trusted private workspace. The operator must verify who can invoke the plugin. The server has no per-caller authorisation. Keep generated profiles temporary, use loopback for the health listener and clean up on exit.
- Validate before running, stop on failure, and report safe corrective guidance. Do not modify the developer's dotenv file, install a daemon or commit binaries.

## Acceptance

- Offline tests exercise mode restrictions, grant checks, synthetic tools, secret isolation, command sequencing, validation failures and cleanup. All repository checks pass.
- The README explains setup, verification, stopping, and switching between demo and live. A live acceptance run requires owner approval, a trusted tunnel and an authorised blog.
