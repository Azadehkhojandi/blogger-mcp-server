"""Authorised access to Blogger drafts over stdio."""

from __future__ import annotations

import http.client
import json
import re
from urllib.parse import parse_qs, urlsplit

from .auth import OAuthProvider
from .blogger_client import BloggerClient, DraftInsert
from .config import Settings
from .content import (
    Resource,
    clean_labels,
    invalid,
    items,
    matches,
    resource,
    valid_id,
    validate_page,
)
from .draft_content import clean_content, clean_title, draft_summary
from .errors import SafeBloggerError, map_http_status, safe_error
from .journal import CreationJournal


def insert_once(request: DraftInsert, blog_id: str, timeout: float) -> Resource:
    """Send one discovery-built POST. http.client has no redirect or retry loop."""
    url = urlsplit(request.uri)
    query = parse_qs(url.query)
    if (
        url.scheme != "https"
        or url.netloc != "blogger.googleapis.com"
        or url.path != f"/v3/blogs/{blog_id}/posts"
        or query.get("isDraft") != ["true"]
        or set(query) - {"isDraft", "alt", "fetchBody"}
    ):
        raise safe_error("ACCESS_DENIED")
    token = request.http.credentials.token
    if not token:
        raise safe_error("REAUTHENTICATION_REQUIRED")
    connection = http.client.HTTPSConnection(url.netloc, timeout=timeout)
    try:
        connection.request(
            "POST",
            f"{url.path}?{url.query}",
            body=request.body.encode(),
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        )
        response = connection.getresponse()
        if response.status in {400, 401, 403, 404, 429}:
            raise map_http_status(response.status)
        if response.status not in {200, 201}:
            raise safe_error("OUTCOME_UNKNOWN")
        return resource(json.loads(response.read(2_000_001)))
    except (OSError, http.client.HTTPException, ValueError, RecursionError):
        raise safe_error("OUTCOME_UNKNOWN") from None
    finally:
        connection.close()


class DraftSession:
    """One verified account, blog and Google service per invocation."""

    def __init__(self, settings: Settings, client: BloggerClient) -> None:
        if (
            settings.mcp_transport != "stdio"
            or settings.blogger_auth_mode != "oauth"
            or settings.blogger_oauth_access != "readwrite"
            or not settings.blogger_enable_writes
            or settings.blogger_enable_publish
            or not isinstance(client.provider, OAuthProvider)
            or client.provider.settings is not settings
        ):
            raise safe_error("ACCESS_DENIED")
        self.settings = settings
        self.client = client
        self.service = client.build_service()
        self.blog_id = str(client.resolve_blog(self.service, settings.blogger_blog_url)["id"])
        self.account = self._role()

    def _role(self) -> str:
        info = self.client.execute(
            self.service.blogUserInfos().get(userId="self", blogId=self.blog_id, maxPosts=0)
        )
        role = resource(info.get("blog_user_info"))
        if (
            resource(info.get("blog")).get("id") != self.blog_id
            or role.get("blogId") != self.blog_id
            or role.get("role") not in ("AUTHOR", "ADMIN")
            or (
                "hasAdminAccess" in role
                and role["hasAdminAccess"] is not (role.get("role") == "ADMIN")
            )
            or not valid_id(role.get("userId"))
        ):
            raise safe_error("ACCESS_DENIED")
        return str(role["userId"])

    def _editable(self, draft_id: str) -> Resource:
        if not valid_id(draft_id):
            raise invalid("draft_id")
        try:
            info = self.client.execute(
                self.service.postUserInfos().get(
                    userId="self", blogId=self.blog_id, postId=draft_id, maxComments=0
                )
            )
        except SafeBloggerError as exc:
            if exc.code == "ACCESS_DENIED":
                raise safe_error("NOT_FOUND") from None
            raise
        post = resource(info.get("post"))
        access = resource(info.get("post_user_info"))
        if (
            not matches(post, self.blog_id, draft_id)
            or post.get("trashed")
            or access.get("userId") != self.account
            or access.get("blogId") != self.blog_id
            or access.get("postId") != draft_id
            or access.get("hasEditAccess") is not True
        ):
            raise safe_error("NOT_FOUND")
        # postUserInfos.get has no view parameter. Blogger may omit status
        # outside an admin view. Check access before requesting that view.
        if "status" not in post:
            try:
                post = self.client.execute(
                    self.service.posts().get(
                        blogId=self.blog_id, postId=draft_id, view="ADMIN", maxComments=0
                    )
                )
            except SafeBloggerError as exc:
                if exc.code == "ACCESS_DENIED":
                    raise safe_error("NOT_FOUND") from None
                raise
        if (
            not matches(post, self.blog_id, draft_id)
            or post.get("status") != "DRAFT"
            or post.get("trashed")
        ):
            raise safe_error("NOT_FOUND")
        return post

    def get(self, draft_id: str) -> Resource:
        post = self._editable(draft_id)
        content = post.get("content")
        if not isinstance(content, str) or len(content.encode()) > 2_000_000:
            raise safe_error("UPSTREAM_UNAVAILABLE")
        return {**draft_summary(post), "content_html": content}

    def list_drafts(self, max_results: int, page_token: str | None) -> Resource:
        validate_page(max_results, page_token)
        result = self.client.execute(
            self.service.posts().list(
                blogId=self.blog_id,
                maxResults=max_results,
                pageToken=page_token,
                fetchBodies=False,
                status=["DRAFT"],
            )
        )
        drafts = []
        for post in items(result)[:max_results]:
            if not matches(post, self.blog_id) or post.get("status", "DRAFT") != "DRAFT":
                continue
            try:
                drafts.append(draft_summary(self._editable(str(post["id"]))))
            except SafeBloggerError as exc:
                if exc.code != "NOT_FOUND":
                    raise
        return {"drafts": drafts, "next_page_token": result.get("nextPageToken")}

    def create(self, title: str, content_html: str, request_id: str, labels: list[str]) -> Resource:
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", request_id):
            raise invalid("request_id (1–128 letters, digits, underscores or hyphens)")
        body: Resource = {
            "title": clean_title(title),
            "content": clean_content(content_html),
            "labels": clean_labels(labels),
        }
        path = self.settings.google_token_file
        if path is None:
            raise safe_error("CONFIGURATION_ERROR")
        journal = CreationJournal(path, self.account, self.blog_id, request_id, body)
        request = self.service.posts().insert(
            blogId=self.blog_id, isDraft=True, fetchBody=False, body=body
        )
        if self._role() != self.account:
            raise safe_error("ACCESS_DENIED")
        existing = journal.reserve()
        if existing is not None:
            return draft_summary(self._editable(existing))
        saved = insert_once(request, self.blog_id, self.client.timeout_seconds)
        if (
            not valid_id(saved.get("id"))
            or saved.get("trashed")
            or ("status" in saved and saved["status"] != "DRAFT")
            or ("blog" in saved and not matches(saved, self.blog_id))
        ):
            raise safe_error("OUTCOME_UNKNOWN")
        post_id = str(saved["id"])
        try:
            # A complete posts.insert response verifies this single creation.
            # Replays always recheck current edit access and status above.
            if matches(saved, self.blog_id, post_id) and saved.get("status") == "DRAFT":
                confirmed = saved
            else:
                confirmed = self._editable(post_id)
            journal.complete(post_id)
        except (SafeBloggerError, OSError):
            raise safe_error("OUTCOME_UNKNOWN") from None
        return draft_summary(confirmed)
