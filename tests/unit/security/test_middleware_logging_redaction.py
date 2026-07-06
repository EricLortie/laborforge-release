from modules.middleware import _safe_headers, _safe_query_params, SAFE_REQUEST_HEADER_KEYS


def test_safe_headers_allowlist_excludes_authorization_and_cookie():
    headers = {
        "host": "localhost:8000",
        "authorization": "Bearer secret-token",
        "cookie": "auth=secret-cookie",
        "content-type": "application/json",
    }

    safe = _safe_headers(headers, allow_keys=SAFE_REQUEST_HEADER_KEYS)

    assert "authorization" not in safe
    assert "cookie" not in safe
    assert safe["host"] == "localhost:8000"
    assert safe["content-type"] == "application/json"


def test_safe_query_params_redacts_values():
    safe = _safe_query_params({"token": "very-secret-token", "q": "search term"})
    assert safe["token"].startswith("<redacted len=")
    assert safe["q"].startswith("<redacted len=")
