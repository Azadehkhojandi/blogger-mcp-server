"""Input validation and safe projections of Blogger post resources."""

from __future__ import annotations

import re
import unicodedata
from datetime import datetime
from typing import cast
from urllib.parse import unquote, urlsplit

from .config import blog_identity
from .errors import SafeBloggerError, safe_error

type Resource = dict[str, object]


def invalid(field: str) -> SafeBloggerError:
    return SafeBloggerError("INVALID_REQUEST", f"Check {field}.")


def resource(value: object) -> Resource:
    return cast(Resource, value) if isinstance(value, dict) else {}


def items(result: Resource) -> list[Resource]:
    values = result.get("items")
    return [resource(v) for v in values] if isinstance(values, list) else []


def valid_id(value: object) -> bool:
    return isinstance(value, str) and re.fullmatch(r"[0-9]{1,20}", value) is not None


def validate_page(limit: int, token: str | None) -> None:
    if type(limit) is not int or not 1 <= limit <= 50:
        raise invalid("max_results (1–50)")
    if token is not None and (not token.strip() or len(token) > 4096 or not token.isprintable()):
        raise invalid("page_token")


def clean_labels(values: list[str]) -> list[str]:
    labels: list[str] = []
    for raw in values:
        value = raw.strip()
        if (
            not value
            or "," in value
            or len(value) > 200
            or any(unicodedata.category(c) == "Cc" for c in raw)
        ):
            raise invalid("labels (nonblank, no commas or control characters)")
        if value not in labels:
            labels.append(value)
    if len(labels) > 50:
        raise invalid("labels (maximum 50)")
    return labels


def timestamp(value: str) -> datetime:
    if (
        re.fullmatch(
            r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?(?:Z|[+-](?:[01]\d|2[0-3]):[0-5]\d)", value
        )
        is None
    ):
        raise invalid("RFC 3339 date with timezone")
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        raise invalid("date") from None


def post_path(url: str, configured: str, canonical: str) -> str:
    try:
        host, port, _ = blog_identity(url)
        base = blog_identity(configured)[2]
        raw = urlsplit(url).path
        path = unquote(raw, errors="strict")
    except ValueError:
        raise invalid("post URL") from None
    if (
        (host, port) not in {blog_identity(configured)[:2], blog_identity(canonical)[:2]}
        or not path.startswith(base + "/")
        or path.endswith("/")
        or "//" in path
        or re.search(r"%(?:2f|5c|25|3f|23)", raw, re.IGNORECASE)
        or "%" in path
        or any(p in {".", ".."} for p in path.split("/"))
        or not url.isprintable()
        or not path.isprintable()
    ):
        raise invalid("post URL")
    return path


def matches(post: Resource, blog_id: str, post_id: str | None = None) -> bool:
    return (
        valid_id(post.get("id"))
        and resource(post.get("blog")).get("id") == blog_id
        and (post_id is None or post["id"] == post_id)
    )


def labels_of(post: Resource) -> list[str]:
    values = post.get("labels")
    return [v for v in values if isinstance(v, str)] if isinstance(values, list) else []


def summary(post: Resource) -> Resource:
    return {
        **{key: post.get(key) for key in ("id", "title", "url", "published", "updated")},
        "labels": labels_of(post),
    }


def article(post: Resource) -> Resource:
    body = post.get("content")
    if not isinstance(body, str) or len(body.encode()) > 2_000_000:
        raise safe_error("UPSTREAM_UNAVAILABLE")
    return {
        **summary(post),
        "content_html": body,
        "author": resource(post.get("author")).get("displayName"),
    }
