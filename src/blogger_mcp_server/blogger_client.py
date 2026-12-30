from __future__ import annotations

import random
import time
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
from .errors import map_http_status, protect_diagnostics, safe_error


class BloggerRequest(Protocol):
    def execute(self) -> dict[str, object]: ...


class BloggerBlogs(Protocol):
    def getByUrl(self, **kwargs: object) -> BloggerRequest: ...

    def get(self, **kwargs: object) -> BloggerRequest: ...


class BloggerPosts(Protocol):
    def list(self, **kwargs: object) -> BloggerRequest: ...


class BloggerService(Protocol):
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

    def _resolve(self, service: BloggerService, configured_url: str) -> dict[str, object]:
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
        return str(self._resolve(self.build_service(), configured_url)["id"])

    def get_blog(self, configured_url: str) -> dict[str, object]:
        blog = self._resolve(self.build_service(), configured_url)
        return {
            "id": str(blog["id"]),
            "name": blog.get("name"),
            "url": blog["url"],
            "description": blog.get("description"),
        }

    def list_posts(self, configured_url: str, max_results: int) -> dict[str, object]:
        service = self.build_service()
        blog_id = self._resolve(service, configured_url)["id"]
        result = self.execute(
            service.posts().list(
                blogId=blog_id,
                maxResults=max_results,
                fetchBodies=False,
                status=["LIVE"],
            )
        )
        items_value = result.get("items", [])
        items: list[dict[str, object]] = []
        if isinstance(items_value, list):
            items = [
                cast(dict[str, object], item) for item in items_value if isinstance(item, dict)
            ]

        posts: list[dict[str, object]] = [
            {
                "id": post["id"],
                "title": post.get("title"),
                "url": post.get("url"),
                "published": post.get("published"),
            }
            for post in items
        ]
        return {
            "posts": posts,
            "next_page_token": result.get("nextPageToken"),
        }
