# SPEC-04 — Private ChatGPT testing with OpenAI Secure MCP Tunnel

Status: Draft

Dependencies: [SPEC-01](spec-01-foundation.md) and [SPEC-02](spec-02-blog-discovery-and-draft-management.md)

## Scope

Let a developer run the existing stdio tools through a private OpenAI Secure MCP Tunnel on a POSIX host. Keep ordinary Blogger startup independent of OpenAI. Exclude public endpoints, shared deployments, remote MCP authentication, publication, scheduling, deletion and in-place edits.

## Requirements

- `make tunnel` starts an authorised live session. Require stdio, OAuth, readonly access, disabled writes and publishing, and an owner-only token with exactly the verified Blogger read-only grant. Reuse SPEC-01 token storage, refresh and blog identity checks.
- `make tunnel-drafts` is a separate owner-only session. Require stdio, exact readwrite OAuth, explicitly enabled writes, disabled publishing and all SPEC-02 permission checks. Leave the other modes unchanged.
- Require local operator approval for each draft call, including reads. Show the operation and escaped request on the controlling terminal, excluding opaque page tokens. Deny on timeout, absent terminal or incorrect confirmation. Never accept approval through MCP. The operator must restrict the plugin to their own account.
- To revise content, retrieve an editable draft and review changes in chat. Only an explicit request for a separate version may use `create_draft` with a new request ID. Preserve the original. Keep in-place editing subject to SPEC-02 DRAFT-06.
- `make tunnel-check` validates the live prerequisites and runs the tunnel client's doctor without starting a persistent tunnel. It must not contact Blogger or initiate consent.
- `make tunnel-demo` exposes the same tools with synthetic data, independent of local Google configuration.
- Find the official client on PATH or through an explicit executable path. Accept the tunnel ID and runtime key from the shell or prompt interactively with hidden key entry. Keep the key out of arguments, files, diagnostics and the Blogger process.
- Limit access to a trusted private workspace. The operator must verify who can invoke the plugin. The server has no per-caller authorisation. Keep generated profiles temporary, use loopback for the health listener and clean up on exit.
- Validate before running, stop on failure, and report safe corrective guidance. Do not modify the developer's dotenv file, install a daemon or commit binaries.

## Acceptance

- Offline tests exercise mode restrictions, grant checks, synthetic tools, secret isolation, command sequencing, validation failures and cleanup. All repository checks pass.
- The README explains setup, verification, stopping, and switching between demo and live. A live acceptance run requires owner approval, a trusted tunnel and an authorised blog.
