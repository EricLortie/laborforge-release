"""
SEO metadata system for public-facing `/discover/*` routes.

Core responsibilities:
- Store per-subject generated + override SEO metadata in `SeoMetadata`
- Resolve effective metadata (override-first, fallback computed)
- Provide helpers for serving initial HTML with OpenGraph/Twitter tags
"""


