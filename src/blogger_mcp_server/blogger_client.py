from __future__ import annotations

import random
import time
from collections import Counter
from datetime import timedelta
from typing import Protocol, cast

import httplib2  # type: ignore[import-untyped]
from google.auth.exceptions import (
    GoogleAuthError,
    RefreshError,
    TransportError,
)
from google_auth_httplib2 import AuthorizedHttp  # type: ignore[import-untyped]
from googleapiclient.discovery import build  # type: ignore[import-untyped]
from googleapiclient.errors import Error as GoogleApiError  # type: ignore[import-untyped]
from googleapiclient.errors import HttpError

from .auth import ApiKeyProvider, OAuthProvider
from .config import blog_identity
from .content import (
    Resource,
    article,
    clean_labels,
    invalid,
    items,
    labels_of,
    matches,
    post_path,
    resource,
    summary,
    timestamp,
    valid_id,
    validate_page,
)
from .errors import SafeBloggerError, map_http_status, protect_diagnostics, safe_error


class BloggerRequest(Protocol):
    def execute(self) -> dict[str, object]: ...


class BloggerBlogs(Protocol):
    def getByUrl(self, **kwargs: object) -> BloggerRequest: ...

    def get(self, **kwargs: object) -> BloggerRequest: ...


class WriteCredentials(Protocol):
    token: str


class AuthorizedTransport(Protocol):
    credentials: WriteCredentials


class DraftInsert(Protocol):
    uri: str
    body: str
    http: AuthorizedTransport


class UserInfo(Protocol):
    def get(self, **kwargs: object) -> BloggerRequest: ...


class BloggerPosts(Protocol):
    def insert(self, **kwargs: object) -> DraftInsert: ...
    def list(self, **kwargs: object) -> BloggerRequest: ...
    def search(self, **kwargs: object) -> BloggerRequest: ...
    def get(self, **kwargs: object) -> BloggerRequest: ...
    def getByPath(self, **kwargs: object) -> BloggerRequest: ...


class BloggerService(Protocol):
    def blogUserInfos(self) -> UserInfo: ...
    def postUserInfos(self) -> UserInfo: ...

    def blogs(self) -> BloggerBlogs: ...

    def posts(self) -> BloggerPosts: ...


class BloggerClient:
    def __init__(
        self,
        provider: ApiKeyProvider | OAuthProvider,
        timeout_seconds: float,
        max_retries: int = 2,
    ) -> None:
        if max_retries < 0:
            raise ValueError("max_retries must be non-negative")
        protect_diagnostics()
        self.provider = provider
        self.timeout_seconds = timeout_seconds
        self.max_retries = max_retries

    def build_service(self) -> BloggerService:
        try:
            if isinstance(self.provider, ApiKeyProvider):
                http = httplib2.Http(timeout=self.timeout_seconds)
                service = build(
                    "blogger",
                    "v3",
                    developerKey=self.provider.api_key,
                    http=http,
                    cache_discovery=False,
                )
                return cast(BloggerService, service)

            credentials = self.provider.credentials()
            http = httplib2.Http(timeout=self.timeout_seconds)
            authorized_http = AuthorizedHttp(credentials, http=http, max_refresh_attempts=0)
            service = build(
                "blogger",
                "v3",
                http=authorized_http,
                cache_discovery=False,
            )
            return cast(BloggerService, service)
        except RefreshError:
            raise safe_error("REAUTHENTICATION_REQUIRED") from None
        except TransportError:
            raise safe_error("UPSTREAM_UNAVAILABLE") from None
        except GoogleAuthError:
            raise safe_error("AUTHENTICATION_REQUIRED") from None
        except TimeoutError:
            raise safe_error("UPSTREAM_TIMEOUT") from None
        except (httplib2.HttpLib2Error, OSError):
            raise safe_error("UPSTREAM_UNAVAILABLE") from None
        except GoogleApiError:
            raise safe_error("UPSTREAM_UNAVAILABLE") from None

    def execute(self, request: BloggerRequest) -> dict[str, object]:
        attempt = -1
        while True:
            attempt += 1
            try:
                return request.execute()
            except HttpError as exc:
                status = getattr(exc.resp, "status", 0)
                if (status in {429} or status >= 500) and attempt < self.max_retries:
                    retry_after = exc.resp.get("retry-after")
                    try:
                        delay = (
                            float(retry_after) if retry_after is not None else (0.25 * (2**attempt))
                        )
                    except (TypeError, ValueError):
                        delay = 0.25 * (2**attempt)
                    time.sleep(min(max(0, delay) + random.uniform(0, 0.1), 5))
                    continue
                raise map_http_status(status) from None
            except TimeoutError:
                raise safe_error("UPSTREAM_TIMEOUT") from None
            except RefreshError:
                raise safe_error("REAUTHENTICATION_REQUIRED") from None
            except TransportError:
                if attempt < self.max_retries:
                    time.sleep(min(0.25 * (2**attempt) + random.uniform(0, 0.1), 5))
                    continue
                raise safe_error("UPSTREAM_UNAVAILABLE") from None
            except GoogleAuthError:
                raise safe_error("AUTHENTICATION_REQUIRED") from None
            except httplib2.HttpLib2Error:
                if attempt < self.max_retries:
                    time.sleep(min(0.25 * (2**attempt) + random.uniform(0, 0.1), 5))
                    continue
                raise safe_error("UPSTREAM_UNAVAILABLE") from None
            except OSError:
                raise safe_error("UPSTREAM_TIMEOUT") from None
            except GoogleApiError:
                raise safe_error("UPSTREAM_UNAVAILABLE") from None

    def resolve_blog(self, service: BloggerService, configured_url: str) -> dict[str, object]:
        blog = self.execute(service.blogs().getByUrl(url=configured_url))
        url = blog.get("url")
        identifier = blog.get("id")
        if (
            not isinstance(url, str)
            or not isinstance(identifier, str)
            or not identifier.isdecimal()
        ):
            raise safe_error("NOT_FOUND")
        try:
            configured = blog_identity(configured_url)
            canonical = blog_identity(url)
            if canonical[1:] != configured[1:]:
                raise safe_error("NOT_FOUND")
            if canonical[0] != configured[0]:
                # Blogger can map a Blogspot address to a custom domain.
                confirmed = self.execute(service.blogs().get(blogId=identifier, fields="id,url"))
                confirmed_url = confirmed.get("url")
                if (
                    confirmed.get("id") != identifier
                    or not isinstance(confirmed_url, str)
                    or blog_identity(confirmed_url) != canonical
                ):
                    raise safe_error("NOT_FOUND")
        except ValueError:
            raise safe_error("NOT_FOUND") from None
        return blog

    def resolve_blog_id(self, configured_url: str) -> str:
        return str(self.resolve_blog(self.build_service(), configured_url)["id"])

    def get_blog(self, configured_url: str) -> dict[str, object]:
        blog = self.resolve_blog(self.build_service(), configured_url)
        return {
            "id": str(blog["id"]),
            "name": blog.get("name"),
            "url": blog["url"],
            "description": blog.get("description"),
            "updated": blog.get("updated"),
            "locale": blog.get("locale"),
            "published_post_count": resource(blog.get("posts")).get("totalItems")
            if isinstance(self.provider, ApiKeyProvider)
            else None,
        }

    def list_posts(
        self,
        configured_url: str,
        max_results: int = 10,
        page_token: str | None = None,
        labels: list[str] | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> Resource:
        validate_page(max_results, page_token)
        start = timestamp(start_date) if start_date is not None else None
        end = timestamp(end_date) if end_date is not None else None
        if start and end and start >= end:
            raise invalid("start_date must precede end_date")
        params = {
            "pageToken": page_token,
            "labels": ",".join(clean_labels(labels)) if labels else None,
            "startDate": start_date,
            "endDate": end_date,
        }
        service = self.build_service()
        blog_id = str(self.resolve_blog(service, configured_url)["id"])
        result = self.execute(
            service.posts().list(
                blogId=blog_id,
                maxResults=max_results,
                fetchBodies=False,
                status=["LIVE"],
                view="READER",
                orderBy="PUBLISHED",
                sortOption="DESCENDING",
                **{k: v for k, v in params.items() if v is not None},
            )
        )
        posts = [
            summary(p)
            for p in items(result)[:max_results]
            if matches(p, blog_id) and p.get("status", "LIVE") == "LIVE" and not p.get("trashed")
        ]
        return {"posts": posts, "next_page_token": result.get("nextPageToken")}

    def list_labels(
        self, configured_url: str, max_results: int = 50, page_token: str | None = None
    ) -> Resource:
        page = self.list_posts(configured_url, max_results, page_token)
        posts = items({"items": page["posts"]})
        counts = Counter(label for post in posts for label in set(labels_of(post)))
        return {
            "labels": [{"label": k, "count": counts[k]} for k in sorted(counts)],
            "scope": "page",
            "posts_scanned": len(posts),
            "next_page_token": page["next_page_token"],
        }

    def _published(
        self, service: BloggerService, blog_id: str, post: Resource, *, body: bool
    ) -> Resource | None:
        if not matches(post, blog_id) or post.get("trashed"):
            return None
        if "status" in post:
            return post if post["status"] == "LIVE" else None
        if isinstance(self.provider, ApiKeyProvider):
            return post  # Anonymous API-key reads only see public resources.
        # Reader responses can omit status. Use the timestamp only to narrow a
        # bounded LIVE lookup and return the confirmed version, never the candidate.
        published = post.get("published")
        if not isinstance(published, str):
            return None
        try:
            date = timestamp(published)
            start = (date - timedelta(seconds=1)).isoformat()
            end = (date + timedelta(seconds=1)).isoformat()
        except (OverflowError, SafeBloggerError):
            return None
        result = self.execute(
            service.posts().list(
                blogId=blog_id,
                fetchBodies=body,
                view="READER",
                status=["LIVE"],
                startDate=start,
                endDate=end,
                maxResults=5,
            )
        )
        return next(
            (
                p
                for p in items(result)
                if matches(p, blog_id, str(post["id"]))
                and p.get("status", "LIVE") == "LIVE"
                and not p.get("trashed")
            ),
            None,
        )

    def get_post(self, configured_url: str, post_id: str) -> Resource:
        if not valid_id(post_id):
            raise invalid("post_id")
        service = self.build_service()
        blog_id = str(self.resolve_blog(service, configured_url)["id"])
        post = self.execute(
            service.posts().get(blogId=blog_id, postId=post_id, view="READER", fetchBody=True)
        )
        if not matches(post, blog_id, post_id):
            raise safe_error("NOT_FOUND")
        live = self._published(service, blog_id, post, body=True)
        if live is None:
            raise safe_error("NOT_FOUND")
        return article(live)

    def get_post_by_url(self, configured_url: str, url: str) -> Resource:
        service = self.build_service()
        blog = self.resolve_blog(service, configured_url)
        canonical = str(blog["url"])
        blog_id = str(blog["id"])
        path = post_path(url, configured_url, canonical)
        post = self.execute(service.posts().getByPath(blogId=blog_id, path=path, view="READER"))
        live = self._published(service, blog_id, post, body=True)
        if live is None or not isinstance(live.get("url"), str):
            raise safe_error("NOT_FOUND")
        try:
            returned = post_path(str(live["url"]), configured_url, canonical)
        except SafeBloggerError:
            raise safe_error("NOT_FOUND") from None
        if returned != path:
            raise safe_error("NOT_FOUND")
        return article(live)

    def search_posts(self, configured_url: str, query: str, max_results: int = 10) -> Resource:
        validate_page(max_results, None)
        if not query.strip() or len(query) > 512:
            raise invalid("query (1–512 characters)")
        service = self.build_service()
        blog_id = str(self.resolve_blog(service, configured_url)["id"])
        result = self.execute(
            service.posts().search(blogId=blog_id, q=query.strip(), fetchBodies=False)
        )
        candidates = items(result)
        posts = []
        for candidate in candidates[:max_results]:
            live = self._published(service, blog_id, candidate, body=False)
            if live is not None:
                posts.append(summary(live))
        truncated = len(candidates) > max_results or bool(result.get("nextPageToken"))
        return {"posts": posts, "truncated": truncated, "has_more": True if truncated else None}
