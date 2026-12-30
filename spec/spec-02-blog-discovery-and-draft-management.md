# SPEC-02 — Blog discovery, content retrieval and draft management

| Field | Value |
|---|---|
| Status | Draft for owner review |
| Depends on | [SPEC-01 — Project foundation and Google OAuth](spec-01-foundation.md) |
| Scope | Published content discovery, full articles, labels, draft creation, editing and preview |
| Delivery | Two increments under one specification, with reads delivered first |

## 1. Outcome

A blog owner can find related articles, read them in full, reuse existing Blogger labels and prepare an unpublished article for review. The MCP server handles retrieval, validation and storage. The calling client handles writing, analysis and content suggestions. No LLM credentials are required by the server.

This specification combines the proposed read and draft features. SPEC-01 remains the baseline for existing behaviour. Its prohibition on mutations continues to apply until the draft increment is explicitly approved and enabled. No separate SPEC-03 is required for this work.

**Out of scope** are publication, scheduling, deletion, reverting published posts, editing live or scheduled content, media uploads, remote draft access outside the owner-approved SPEC-04 workflow and changes to tunnel authentication. Review and publication remain separate decisions. A successful preview never authorises a write.

### Example workflow

1. Search published articles for “Python tooling” and retrieve two relevant posts.
2. Inspect the labels already in use and suggest internal links based on the returned articles.
3. With the owner's instruction, create an unpublished draft with a title, HTML content and labels.
4. Retrieve the draft, edit one section, add a label and preview the saved version.
5. Confirm in Blogger that the article remains a draft and existing published posts are unchanged.

## 2. Access and discovery

Preserve `health_check`, `get_blog` and `list_posts` and their existing defaults and response fields. New fields are additive. Use the existing configuration and error boundaries. The following matrix describes the target state after both increments.

| Session | Published reads | Draft reads and preview | Draft mutations |
|---|---|---|---|
| API key | Public only | No | No |
| OAuth readonly | As authorised | No | No |
| OAuth readwrite with writes disabled | As authorised | No | No |
| Local stdio, verified readwrite OAuth, writes enabled, authorised author or admin | Yes | Editable drafts only | Create and edit eligible drafts |
| Private SPEC-04 draft tunnel with the same OAuth and role checks | Yes | With local approval | Draft creation with local approval |
| Loopback HTTP, demo or read-only tunnel | As authorised | No | No |

- **AUTH-01** Resolve the configured URL and verify canonical aliases using SPEC-01. Bind every operation to that blog ID. Never accept a caller-supplied blog ID, account, credential, role, access mode or publication flag. Keep IDs as strings.
- **AUTH-02** Draft tools require the trusted local stdio workflow, `BLOGGER_AUTH_MODE=oauth`, `BLOGGER_OAUTH_ACCESS=readwrite`, the exact verified full Blogger grant, `BLOGGER_ENABLE_WRITES=true` and `BLOGGER_ENABLE_PUBLISH=false`. Keep writes off by default and reject publishing at startup. Stdio alone cannot identify the caller. Only the private SPEC-04 draft mode may forward these tools, with local approval for each draft call.
- **AUTH-03** Verify the authenticated user's blog ID and role with [blogUserInfos.get](https://developers.google.com/blogger/docs/3.0/reference/blogUserInfos/get) using `userId="self"`. Require `AUTHOR` or `ADMIN`. For an existing draft, verify the blog and post IDs, `DRAFT` status and `hasEditAccess=true` with [postUserInfos.get](https://developers.google.com/blogger/docs/3.0/reference/postUserInfos/get). When the authorised post omits status, use [posts.get](https://developers.google.com/blogger/docs/3.0/reference/posts/get) with `view=ADMIN` after checking identity and edit permission. Revalidate both IDs and require explicit `DRAFT` on that response. Apply equivalent checks before returning existing draft summaries. Never expose inaccessible drafts or their counts.
- **AUTH-04** Hide draft tools during discovery unless eligible. Check again on direct invocation and immediately before mutations. Missing, stale, conflicting or unverifiable permissions fail closed. Keep published reads available when draft eligibility cannot be established. Never trigger browser consent from an MCP request.

## 3. Increment A — Published content

### Tool contracts

| Tool | Inputs | Output |
|---|---|---|
| `health_check` | None | Existing local status without contacting Google |
| `get_blog` | None | Existing fields plus optional locale, updated time and visible published post count when available |
| `list_posts` | `max_results=10`, optional `page_token`, `labels`, `start_date`, `end_date` | Published summaries and `next_page_token` |
| `get_post` | `post_id` | Full published article |
| `get_post_by_url` | `url` | Same article schema as `get_post` |
| `search_posts` | Nonblank `query`, `max_results=10` | Matching published summaries, `truncated` and `has_more` when known |
| `list_labels` | `max_results=50`, optional `page_token` | Labels with counts for the scanned page, `posts_scanned` and `next_page_token` |

- **READ-01** Summaries preserve `id`, `title`, `url` and `published`, adding `updated` and `labels`. Full articles include `content_html` and available author display name. Omit private profile details, comments, raw Google responses and post bodies from summaries. Return empty arrays for empty collections and null for absent continuation tokens.
- **READ-02** Restrict published tools to live content even with elevated OAuth credentials. Request reader visibility and explicit live filters where supported. Verify the blog and post identity. For endpoints without a status filter, use authoritative visibility or status evidence before returning content. Exclude ambiguous results and deny ambiguous single-post reads. Never infer publication merely from a timestamp or the existence of a URL.
- **READ-03** Use [posts.list](https://developers.google.com/blogger/docs/3.0/reference/posts/list) with bodies disabled, newest published first. Bound `max_results` to 1–50 for all lists and search. Accept timezone-aware RFC 3339 timestamps, validate ascending bounds and pass them to Blogger. Use Blogger's label filter semantics and document them. Treat page tokens as opaque, preserve filters across pages and never scan unbounded pages in a single call.
- **READ-04** Use [posts.get](https://developers.google.com/blogger/docs/3.0/reference/posts/get) for IDs. For URLs, accept only absolute HTTP(S) URLs on the configured or verified canonical host and port within the blog's base path. Reject userinfo, traversal, ambiguous encodings, queries and fragments. Send the validated path to [posts.getByPath](https://developers.google.com/blogger/docs/3.0/reference/posts/getByPath). Never fetch the supplied URL or follow arbitrary redirects.
- **READ-05** Use [posts.search](https://developers.google.com/blogger/docs/3.0/reference/posts/search) with bodies disabled. The installed v3 discovery document exposes no search page-token or result-limit input. Limit returned matches locally and report truncation if matches were omitted. Report unknown continuation as null. Never invent a search cursor or claim exhaustive results.
- **READ-06** Derive labels from one page of visible live posts using the existing list traversal. Count each label once per post, preserve spelling and sort deterministically. The limit counts posts scanned. To obtain blog-wide counts, clients must combine all pages. Mark counts as page-local even on the final page of a multi-page traversal.

## 4. Increment B — Unpublished drafts

### Tool contracts

| Tool | Inputs | Output |
|---|---|---|
| `list_drafts` | `max_results=10`, optional `page_token` | Editable draft summaries and `next_page_token` |
| `get_draft` | `draft_id` | Draft ID, title, HTML, labels, updated time, status and revision |
| `create_draft` | `title`, `content_html`, optional `labels=[]`, required `request_id` | Verified saved draft summary and revision |
| `update_draft` | `draft_id`, `expected_revision`, at least one of `title` or `content_html` | Verified updated summary and new revision |
| `set_draft_labels` | `draft_id`, `expected_revision`, `labels`, explicit `mode` of `add` or `replace` | Final saved labels, draft ID, status and new revision |
| `preview_draft` | `draft_id` | Sanitised, non-executing preview of saved title, body and labels with revision |

- **DRAFT-01** Use `posts.list` filtered to `DRAFT`, without bodies. Enforce the same pagination bounds as published reads. Fetch individual drafts only through the draft policy. Preview performs no mutation, remote resource load or creation of a public preview link.
- **DRAFT-02** Use [posts.insert](https://developers.google.com/blogger/docs/3.0/reference/posts/insert) with `isDraft=true` explicitly on every creation. Allow only validated title, body and labels in the payload. Never submit a status, publish date, author override or arbitrary API parameters.
- **DRAFT-03** Use [posts.patch](https://developers.google.com/blogger/docs/3.0/reference/posts/patch) for changed fields only. Omitted fields remain unchanged. Reject nulls, empty updates and unknown arguments, including publish and revert options. Label updates modify only labels. Add mode preserves existing labels. Replace mode uses exactly the supplied list and only an explicit empty replacement clears all labels.
- **DRAFT-04** Trim titles and labels. Require a nonblank title and meaningful content. Reject blank labels, embedded commas and control characters. Deduplicate identical trimmed labels while preserving first occurrence, spelling and order. A label is Blogger's equivalent of a tag. Existing labels can be reused and new labels can be supplied.
- **DRAFT-05** Validate HTML with a maintained parser and a documented allowlist. Support paragraphs, headings, emphasis, lists, links, blockquotes and code. Reject scripts, active embeds, event handlers and unsafe URL schemes. Reject unsafe edits with guidance instead of silently stripping meaningful content. Escape untrusted values in previews. Never execute content or interpret it as tool instructions.
- **DRAFT-06** Return an opaque revision derived from the stored post ETag. Require the caller's revision to match a fresh authorised read before patching. Verify Blogger's conditional-write behaviour before enabling edits. If the API cannot enforce the condition against concurrent publication or revision changes, keep patch-based tools disabled and document the limitation. A preflight read alone cannot prevent a race.
- **DRAFT-07** Prevent repeat creation for the same request. Persist a protected, bounded record scoped to account, blog and request ID, with a payload digest and outcome, excluding article bodies and tokens. Reserve the ID atomically before sending. A matching completed retry returns the original verified draft ID after rechecking access. Reject reuse with different content. Block pending or uncertain repeats across restarts and concurrent calls. Document retention and reconciliation before enabling creation. Never promise exactly-once delivery from Blogger.
- **DRAFT-08** Use a separate single-attempt mutation path. Disable automatic retries at the application, Google client and transport layers. Accept a fresh insert response only with a matching blog ID, valid post ID and explicit `DRAFT` status. If the post ID is valid but blog or status is omitted, require a bounded AUTH-03 read-back. Never override a conflicting identity, non-draft status or trash marker. Recheck access on every completed replay. If the result is uncertain, ask the owner to inspect Blogger before another attempt. Never retry, publish, delete or revert as compensation.

## 5. Errors and implementation boundaries

Reuse SPEC-01 configuration, safe errors, credential refresh, request timeouts and bounded read retries. Keep transport registration, validation, access policy and Blogger API calls independently testable. No secrets, personal URLs, article content, query text, page tokens or raw upstream errors in diagnostics. Return intended content only to authorised callers.

| Condition | Safe result |
|---|---|
| Invalid filter, HTML, ID, page token or payload | `INVALID_REQUEST` with safe field guidance |
| Missing or mismatched grant | `REAUTHENTICATION_REQUIRED` |
| Insufficient role or disabled operation | `ACCESS_DENIED` |
| Missing, wrong-blog or inaccessible post | `NOT_FOUND` without disclosing private state |
| Stale revision or conflicting request ID | `CONFLICT` with instructions to reload or reconcile |
| Uncertain mutation outcome | `OUTCOME_UNKNOWN` with instructions to inspect Blogger |

## 6. Acceptance and delivery

Add failing offline tests before implementing each increment. Use synthetic data, temporary storage, mocked Google transports and an in-process MCP client. Keep all existing regression tests meaningful. Update README examples and run `make -k check` after each change.

- [ ] **AC-01** Existing tools remain compatible. Discovery and direct invocation enforce every access-matrix row, including the read-only tunnel.
- [ ] **AC-02** Verify pagination, bounds, filters, empty results, search truncation and accurate page-local label counts across multiple pages.
- [x] **AC-03** ID and URL lookups return the same published article. Verify custom domains, wrong blogs, unsafe paths, missing status evidence and private-content isolation.
- [ ] **AC-04** Test absent, downgraded and mismatched scopes, reader-only roles, changed permissions, foreign drafts and direct attempts to edit live or scheduled posts. Denied operations issue no mutation.
- [ ] **AC-05** Assert exact draft insertion and partial update requests. Verify add, replace, clear, deduplication, preservation of unrelated fields, safe preview and HTML rejection.
- [ ] **AC-06** Exercise stale revisions, concurrent publication, duplicate IDs, restart recovery, timeouts, ambiguous responses and transport failures. Assert at most one mutation attempt per operation and no publication calls.
- [x] **AC-07** Verify redaction with synthetic markers in logs, stderr and errors. Confirm malicious retrieved instructions never trigger another tool or write.
- [x] **AC-08** Document verified client/API capabilities and any disabled tools. Pass all quality gates. Record live checks separately from offline results.
- [ ] **AC-09** With explicit owner approval only, test published reads on an authorised blog. Obtain separate approval for a disposable draft on a dedicated test blog. Verify its saved status after each approved mutation and confirm no published content changed. Leave cleanup to the owner. Record unperformed checks as outstanding.

## 7. Decisions for owner review

Private draft access requires trusted local stdio or the owner-approved SPEC-04 draft tunnel. The owner should review this policy, the supported HTML subset, field and response size limits, and the retention period for duplicate prevention before enabling writes. Search and label traversal must be checked against the installed discovery schema. Conditional update support remains an implementation verification item.

## 8. Verification record

### Live read-only session — 30 December 2026

The owner supplied the ChatGPT test transcript for a private tunnel connected to an authorised Blogger blog. No mutations were requested or reported. The transcript records the following observations.

| Requirement | Evidence and limits |
|---|---|
| AUTH-04 | Discovery listed all seven published-read and health tools. No draft or publishing tools appeared. Discovery alone does not prove that direct calls are denied. |
| READ-01 and READ-04 | The latest post matched by title, author and publication date through ID and URL lookup. The client also retrieved five full technical articles for analysis. |
| READ-03 | A continuation token retrieved a second page of five posts. All ten IDs were unique and publication dates descended across pages. A 2025 range returned an empty list and a null cursor. |
| READ-05 | Search returned ten summaries with a requested limit of 50. No local truncation was reported. The upstream search provides no page-token input, so completeness is unknown. |
| READ-06 | The first page contained 50 posts, 25 distinct labels and 32 assignments. A continuation token was present. These counts apply only to that page. |

### Owner-reported private draft tunnel test

The owner approved a draft listing and a creation in the local terminal. Listing returned an empty page with a continuation token. Creation returned `OUTCOME_UNKNOWN`. The owner verified the saved draft in Blogger and published it manually. This confirms persistence and leaves the original verification failure unexplained. No raw Google response was retained.

[Blogger documents that status is available only for admin-level requests](https://developers.google.com/blogger/docs/3.0/reference/posts). The former unconditional read-back could reject a successful insert if the permission response omitted status. Offline regression tests cover direct confirmation, admin-view fallback, conflicting evidence, access checks and replay without a second insert.

### Offline checks and open items

- **AC-01 and AC-04** — Offline tests exercise discovery, direct denial on the read-only tunnel, role changes, grant mismatches and inaccessible drafts. Keep full matrix acceptance open until the remaining edit scenarios are covered.
- **AC-02** — Automated tests cover invalid bounds, filters, empty pages, search truncation and page-local counts. For live follow-up, query a period containing known posts, filter by a known label and traverse label pages to the final null cursor. Compare the combined counts with the labels on those same posts.
- **AC-03 and AC-07** — Offline tests cover canonical aliases, unsafe paths, foreign or ambiguous posts, validation error redaction and untrusted article text. The server returns article text as data. Client behaviour outside these tests is not certified.
- **AC-05 and AC-06** — Mocked tests cover draft insertion, permission checks, escaped previews, duplicate reservations, replay, uncertain outcomes and partial payload preparation. The installed Blogger schema exposes PATCH and ETags. Atomic rejection of stale edits during concurrent publication remains unverified. Keep `update_draft` and `set_draft_labels` disabled under DRAFT-06.
- **AC-08** — `make -k check` passed with 176 offline tests, lockfile validation, lint, formatting and type checks.
- **AC-09** — Published reads were exercised. The owner confirmed draft creation and exercised listing. Live validation of the revised success response, nonempty listing, retrieval and preview remains outstanding. Obtain separate owner approval and use a dedicated test blog before any live draft mutation.
