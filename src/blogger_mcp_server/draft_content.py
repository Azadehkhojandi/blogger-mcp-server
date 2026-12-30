"""Validate draft input and serialise only a small, passive HTML subset."""

from __future__ import annotations

import html
import re
from html.parser import HTMLParser
from typing import Literal
from urllib.parse import urlsplit

from .content import Resource, clean_labels, invalid, labels_of
from .errors import safe_error

TAGS = {
    "p",
    "br",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "strong",
    "b",
    "em",
    "i",
    "ul",
    "ol",
    "li",
    "a",
    "blockquote",
    "pre",
    "code",
}


class DraftHTML(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.stack: list[str] = []
        self.output: list[str] = []
        self.meaningful = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag not in TAGS or len(self.stack) >= 64:
            raise invalid("content_html tags or nesting")
        attr = ""
        if attrs:
            if tag != "a" or len(attrs) != 1 or attrs[0][0] != "href":
                raise invalid("content_html attributes (only a href is supported)")
            href = attrs[0][1] or ""
            try:
                parsed = urlsplit(href)
                if (
                    parsed.scheme not in {"http", "https"}
                    or not parsed.hostname
                    or parsed.username is not None
                    or not re.match(r"^https?://", href, re.IGNORECASE)
                    or not href.isprintable()
                    or "\\" in href
                ):
                    raise ValueError
            except ValueError:
                raise invalid("content_html links (absolute HTTP or HTTPS only)") from None
            attr = f' href="{html.escape(href)}"'
        self.output.append(f"<{tag}{attr}>")
        if tag != "br":
            self.stack.append(tag)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag != "br":
            raise invalid("content_html self-closing tag")
        self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag: str) -> None:
        if not self.stack or self.stack.pop() != tag:
            raise invalid("content_html closing tags")
        self.output.append(f"</{tag}>")

    def handle_data(self, data: str) -> None:
        self.output.append(html.escape(data, quote=False))
        self.meaningful |= bool(data.strip())

    def handle_comment(self, data: str) -> None:
        raise invalid("content_html comments")

    def handle_decl(self, decl: str) -> None:
        raise invalid("content_html declarations")

    handle_pi = handle_comment
    unknown_decl = handle_comment


def clean_content(value: str) -> str:
    if len(value.encode()) > 500_000:
        raise invalid("content_html (maximum 500000 UTF-8 bytes)")
    parser = DraftHTML()
    try:
        parser.feed(value)
        parser.close()
    except (ValueError, AssertionError):
        raise invalid("content_html") from None
    result = "".join(parser.output)
    if parser.stack or not parser.meaningful or len(result.encode()) > 500_000:
        raise invalid("content_html (balanced HTML with visible text within 500000 bytes)")
    return result


def clean_title(value: str) -> str:
    title = value.strip()
    if not title or len(title) > 250 or not value.isprintable() or "<" in title or ">" in title:
        raise invalid("title (1–250 plain text characters)")
    return title


def draft_summary(post: Resource) -> Resource:
    return {
        **{k: post.get(k) for k in ("id", "title", "updated", "status")},
        "labels": labels_of(post),
        "revision": post.get("etag"),
    }


def preview(draft: Resource) -> Resource:
    return {
        **draft,
        "title": html.escape(str(draft["title"])),
        "content_html": html.escape(str(draft["content_html"])),
        "labels": [html.escape(label) for label in labels_of(draft)],
    }


def edit_fields(current: Resource, expected_revision: str, changes: Resource) -> Resource:
    """Prepare only partial update fields. No PATCH transport until DRAFT-06 is verified."""
    if (
        not expected_revision
        or current.get("etag") != expected_revision
        or current.get("status") != "DRAFT"
    ):
        raise safe_error("CONFLICT")
    if not changes or changes.keys() - {"title", "content_html"}:
        raise invalid("draft fields")
    body: Resource = {}
    for key, value in changes.items():
        if not isinstance(value, str):
            raise invalid(key)
        if key == "title":
            body["title"] = clean_title(value)
        else:
            body["content"] = clean_content(value)
    return body


def label_fields(
    current: Resource, expected_revision: str, labels: list[str], mode: Literal["add", "replace"]
) -> Resource:
    if (
        not expected_revision
        or current.get("etag") != expected_revision
        or current.get("status") != "DRAFT"
    ):
        raise safe_error("CONFLICT")
    if mode not in ("add", "replace") or (mode == "add" and not labels):
        raise invalid("label mode or labels")
    return {"labels": clean_labels((labels_of(current) if mode == "add" else []) + labels)}
