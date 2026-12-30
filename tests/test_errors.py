from blogger_mcp_server.errors import map_http_status


def test_http_status_mapping():
    assert map_http_status(400).code == "INVALID_REQUEST"
    assert map_http_status(401).code == "AUTHENTICATION_REQUIRED"
    assert map_http_status(403).code == "ACCESS_DENIED"
    assert map_http_status(404).code == "NOT_FOUND"
    assert map_http_status(429).code == "RATE_LIMITED"
    assert map_http_status(503).code == "UPSTREAM_UNAVAILABLE"


def test_safe_error_does_not_include_marker():
    error = map_http_status(403)
    marker = "synthetic-secret-marker"
    assert marker not in str(error)
