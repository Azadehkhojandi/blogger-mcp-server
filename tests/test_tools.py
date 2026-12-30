from blogger_mcp_server.config import Settings
from blogger_mcp_server.server import configure, get_blog, health_check, list_posts


class FakeClient:
    def get_blog(self, url):
        return {"id": "1", "name": "Synthetic", "url": url, "description": "Test"}

    def list_posts(self, url, max_results, page_token, labels, start_date, end_date):
        return {
            "posts": [{"id": "p1", "title": "Post", "url": url, "published": "2026-01-01"}],
            "next_page_token": None,
        }


def test_health_check():
    assert health_check()["status"] == "healthy"


def test_configured_tools(monkeypatch):
    settings = Settings(
        blogger_blog_url="https://example.blogspot.com/",
        blogger_auth_mode="api_key",
        blogger_api_key="synthetic-secret",
    )
    configure(settings, FakeClient())

    blog = get_blog()
    posts = list_posts(5)

    assert blog["id"] == "1"
    assert len(posts["posts"]) == 1


def test_max_results_validation():
    settings = Settings(
        blogger_blog_url="https://example.blogspot.com/",
        blogger_auth_mode="api_key",
        blogger_api_key="synthetic-secret",
    )
    configure(settings, FakeClient())

    import pytest

    with pytest.raises(ValueError):
        list_posts(51)
