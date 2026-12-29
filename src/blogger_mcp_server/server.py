from fastmcp import FastMCP
from googleapiclient.discovery import build
from pydantic_settings import BaseSettings, SettingsConfigDict
from googleapiclient.errors import HttpError

class Settings(BaseSettings):
    blogger_blog_url: str
    blogger_api_key: str

    model_config = SettingsConfigDict(
        env_file=".env",
        extra="ignore",
    )


settings = Settings()
mcp = FastMCP("Blogger MCP Server")


def get_blogger_service():
    return build(
        "blogger",
        "v3",
        developerKey=settings.blogger_api_key,
        cache_discovery=False,
    )


def resolve_blog_id(service) -> str:
    blog = service.blogs().getByUrl(
        url=settings.blogger_blog_url
    ).execute()

    return blog["id"]


@mcp.tool
def get_blog() -> dict:
    """Retrieve information about the configured blog."""
    try:
        service = get_blogger_service()

        blog = service.blogs().getByUrl(
            url=settings.blogger_blog_url
        ).execute()

        return {
            "id": blog["id"],
            "name": blog.get("name"),
            "url": blog.get("url"),
            "description": blog.get("description"),
        }

    except HttpError as exc:
        status = exc.resp.status

        messages = {
            400: "Invalid Blogger API request.",
            401: "Authentication failed.",
            403: "Access denied. Check API permissions.",
            404: "Blog not found. Check the configured URL.",
            429: "Blogger API rate limit exceeded.",
        }

        raise RuntimeError(
            messages.get(status, "Blogger API request failed.")
        ) from None


@mcp.tool
def list_posts(max_results: int = 10) -> dict:
    """List published posts from the configured blog."""
    if not 1 <= max_results <= 50:
        raise ValueError("max_results must be between 1 and 50")

    service = get_blogger_service()
    blog_id = resolve_blog_id(service)

    result = service.posts().list(
        blogId=blog_id,
        maxResults=max_results,
        fetchBodies=False,
    ).execute()

    return {
        "posts": [
            {
                "id": post["id"],
                "title": post.get("title"),
                "url": post.get("url"),
                "published": post.get("published"),
            }
            for post in result.get("items", [])
        ],
        "next_page_token": result.get("nextPageToken"),
    }




@mcp.tool
def health_check() -> dict:
    """Check whether the Blogger MCP server is running."""
    return {
        "status": "healthy",
        "service": "blogger-mcp-server",
    }


if __name__ == "__main__":
    mcp.run()