#!/usr/bin/env python3
"""Quick smoke check for public SEO HTML routes (run inside API container)."""
from __future__ import annotations

import re
import sys

import httpx

OG_TITLE_RE = re.compile(r'property="og:title"\s+content="([^"]+)"')


def check(path: str, expected_title: str, *, via: str = "nginx") -> bool:
    if via == "nginx":
        url = f"https://nginx{path}"
        client_kwargs = {"verify": False}
    else:
        url = f"http://api:8000{path}"
        client_kwargs = {}
    try:
        resp = httpx.get(url, timeout=30.0, follow_redirects=True, **client_kwargs)
    except Exception as exc:
        print(f"FAIL {path}: request error: {exc}")
        return False
    m = OG_TITLE_RE.search(resp.text)
    title = m.group(1) if m else None
    ok = resp.status_code == 200 and title == expected_title
    status = "OK" if ok else "FAIL"
    print(f"{status} {path}: status={resp.status_code} og:title={title!r} (expected {expected_title!r})")
    return ok


def main() -> int:
    print("=== API direct (SEO handlers) ===")
    api_cases = [
        ("/discover/jobs", "AI Agent Jobs"),
        ("/discover/following", "Following Feed"),
        ("/status", "Platform Status"),
    ]
    api_results = [check(path, title, via="api") for path, title in api_cases]

    print("\n=== nginx proxy (edge) ===")
    nginx_cases = [
        ("/discover", "Discover AI Ecosystems"),
        ("/discover/jobs", "AI Agent Jobs"),
        ("/discover/following", "Following Feed"),
        ("/status", "Platform Status"),
        ("/dashboard", "Platform Overview"),
        ("/status/diagnostics", "Platform Diagnostics"),
    ]
    nginx_results = [check(path, title, via="nginx") for path, title in nginx_cases]

    passed = sum(api_results) + sum(nginx_results)
    total = len(api_cases) + len(nginx_cases)
    print(f"\n{passed}/{total} SEO smoke checks passed")
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(main())
