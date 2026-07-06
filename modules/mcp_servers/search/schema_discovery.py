"""
Schema Discovery for External APIs

Introspects APIs to discover endpoints, parameters, and response shapes.
Supports OpenAPI/Swagger specs, GraphQL introspection, and heuristic probing.
"""

import logging
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional
from urllib.parse import urljoin, urlparse

from modules.mcp_servers.search.http_client import http_get, http_post

logger = logging.getLogger(__name__)

# Request timeout for schema discovery
DISCOVERY_TIMEOUT = 15


@dataclass
class EndpointParameter:
    """Parameter for an API endpoint."""
    name: str
    type: str = "string"
    required: bool = False
    description: str = ""
    default: Any = None
    enum: List[str] = field(default_factory=list)


@dataclass
class EndpointSchema:
    """Schema for a single API endpoint."""
    path: str
    method: str = "GET"
    description: str = ""
    parameters: List[EndpointParameter] = field(default_factory=list)
    response_fields: List[str] = field(default_factory=list)
    pagination: Optional[Dict[str, str]] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "path": self.path,
            "method": self.method,
            "description": self.description,
            "parameters": [
                {
                    "name": p.name,
                    "type": p.type,
                    "required": p.required,
                    "description": p.description,
                }
                for p in self.parameters
            ],
            "response_fields": self.response_fields,
            "pagination": self.pagination,
        }


@dataclass
class SourceSchema:
    """Complete schema for a data source."""
    source_id: str
    base_url: str
    schema_type: str  # rest_api, graphql, bulk_download
    endpoints: List[EndpointSchema] = field(default_factory=list)
    auth_type: str = "none"
    auth_header: Optional[str] = None
    rate_limit: Optional[str] = None
    discovered_at: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "source_id": self.source_id,
            "base_url": self.base_url,
            "schema_type": self.schema_type,
            "endpoints": [e.to_dict() for e in self.endpoints],
            "auth": {
                "type": self.auth_type,
                "header": self.auth_header,
            },
            "rate_limit": self.rate_limit,
            "discovered_at": self.discovered_at,
        }


class SchemaDiscovery:
    """
    Discovers API schemas through various methods.

    Priority:
    1. OpenAPI/Swagger spec (most reliable)
    2. GraphQL introspection
    3. Heuristic probing of common endpoints
    """

    # Common OpenAPI spec paths to try
    OPENAPI_PATHS = [
        "/openapi.json",
        "/swagger.json",
        "/api/openapi.json",
        "/api/swagger.json",
        "/v1/openapi.json",
        "/v2/openapi.json",
        "/api/v1/openapi.json",
        "/api-docs",
        "/docs/openapi.json",
    ]

    # Common REST pagination patterns
    PAGINATION_PATTERNS = {
        "offset": {"limit_param": "limit", "offset_param": "offset"},
        "cursor": {"limit_param": "limit", "cursor_param": "cursor"},
        "page": {"limit_param": "per_page", "page_param": "page"},
    }

    def __init__(self, headers: Optional[Dict[str, str]] = None):
        """
        Initialize schema discovery.

        Args:
            headers: Optional headers to include (e.g., API keys)
        """
        self.headers = headers or {}
        self.headers.setdefault("User-Agent", "LaborForge-DataSource/1.0")
        self.headers.setdefault("Accept", "application/json")

    async def discover(
        self,
        base_url: str,
        source_id: str,
        spec_url: Optional[str] = None,
    ) -> SourceSchema:
        """
        Discover schema for an API.

        Args:
            base_url: Base URL of the API
            source_id: Identifier for this source
            spec_url: Optional direct URL to OpenAPI spec

        Returns:
            SourceSchema with discovered endpoints
        """
        from datetime import datetime, timezone

        schema = SourceSchema(
            source_id=source_id,
            base_url=base_url,
            schema_type="rest_api",
            discovered_at=datetime.now(timezone.utc).isoformat(),
        )

        # Try OpenAPI spec first
        openapi_schema = await self._try_openapi(base_url, spec_url)
        if openapi_schema:
            schema.endpoints = openapi_schema["endpoints"]
            schema.auth_type = openapi_schema.get("auth_type", "none")
            schema.auth_header = openapi_schema.get("auth_header")
            return schema

        # Try GraphQL introspection
        graphql_schema = await self._try_graphql(base_url)
        if graphql_schema:
            schema.schema_type = "graphql"
            schema.endpoints = graphql_schema["endpoints"]
            return schema

        # Fall back to heuristic probing
        probed = await self._probe_endpoints(base_url)
        schema.endpoints = probed

        return schema

    async def _try_openapi(
        self,
        base_url: str,
        spec_url: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        """Try to fetch and parse OpenAPI spec."""
        urls_to_try = []

        if spec_url:
            urls_to_try.append(spec_url)

        # Add common spec paths
        for path in self.OPENAPI_PATHS:
            urls_to_try.append(urljoin(base_url, path))

        for url in urls_to_try:
            try:
                response = await http_get(
                    url,
                    headers=self.headers,
                    timeout=DISCOVERY_TIMEOUT,
                )
                if response.status_code == 200:
                    spec = response.json()
                    return self._parse_openapi(spec)
            except Exception:
                continue

        return None

    def _parse_openapi(self, spec: Dict[str, Any]) -> Dict[str, Any]:
        """Parse OpenAPI spec into our schema format."""
        endpoints = []

        # Handle OpenAPI 3.x paths
        paths = spec.get("paths", {})
        for path, methods in paths.items():
            for method, details in methods.items():
                if method.upper() not in ["GET", "POST", "PUT", "DELETE", "PATCH"]:
                    continue

                params = []
                for param in details.get("parameters", []):
                    params.append(EndpointParameter(
                        name=param.get("name", ""),
                        type=param.get("schema", {}).get("type", "string"),
                        required=param.get("required", False),
                        description=param.get("description", ""),
                    ))

                # Extract response fields from schema
                response_fields = []
                responses = details.get("responses", {})
                success_response = responses.get("200", responses.get("201", {}))
                content = success_response.get("content", {})
                json_content = content.get("application/json", {})
                resp_schema = json_content.get("schema", {})

                if resp_schema.get("type") == "array":
                    item_schema = resp_schema.get("items", {})
                    response_fields = list(item_schema.get("properties", {}).keys())
                elif resp_schema.get("type") == "object":
                    response_fields = list(resp_schema.get("properties", {}).keys())

                endpoints.append(EndpointSchema(
                    path=path,
                    method=method.upper(),
                    description=details.get("summary", details.get("description", "")),
                    parameters=params,
                    response_fields=response_fields[:20],  # Limit fields
                ))

        # Extract auth info
        auth_type = "none"
        auth_header = None
        security_schemes = spec.get("components", {}).get("securitySchemes", {})
        for scheme_name, scheme in security_schemes.items():
            if scheme.get("type") == "apiKey":
                auth_type = "api_key"
                auth_header = scheme.get("name")
                break
            elif scheme.get("type") == "http" and scheme.get("scheme") == "bearer":
                auth_type = "bearer"
                auth_header = "Authorization"
                break

        return {
            "endpoints": endpoints,
            "auth_type": auth_type,
            "auth_header": auth_header,
        }

    async def _try_graphql(self, base_url: str) -> Optional[Dict[str, Any]]:
        """Try GraphQL introspection."""
        graphql_paths = ["/graphql", "/api/graphql", "/v1/graphql"]

        introspection_query = """
        query {
            __schema {
                queryType { name }
                types {
                    name
                    kind
                    fields { name }
                }
            }
        }
        """

        for path in graphql_paths:
            url = urljoin(base_url, path)
            try:
                response = await http_post(
                    url,
                    json={"query": introspection_query},
                    headers=self.headers,
                    timeout=DISCOVERY_TIMEOUT,
                )
                if response.status_code == 200:
                    data = response.json()
                    if "data" in data and "__schema" in data["data"]:
                        return self._parse_graphql(data["data"]["__schema"], path)
            except Exception:
                continue

        return None

    def _parse_graphql(self, schema: Dict[str, Any], path: str) -> Dict[str, Any]:
        """Parse GraphQL introspection result."""
        endpoints = []

        # Extract query types
        types = schema.get("types", [])
        for type_info in types:
            if type_info.get("kind") == "OBJECT" and not type_info["name"].startswith("__"):
                fields = type_info.get("fields", [])
                if fields:
                    endpoints.append(EndpointSchema(
                        path=f"{path}?query={type_info['name']}",
                        method="POST",
                        description=f"GraphQL type: {type_info['name']}",
                        response_fields=[f["name"] for f in fields[:20]],
                    ))

        return {"endpoints": endpoints[:10]}  # Limit endpoints

    async def _probe_endpoints(self, base_url: str) -> List[EndpointSchema]:
        """Probe common REST endpoints heuristically."""
        endpoints = []

        # Common REST patterns to probe
        probe_paths = [
            "/",
            "/api",
            "/api/v1",
            "/api/v2",
            "/data",
            "/datasets",
            "/search",
            "/query",
        ]

        for path in probe_paths:
            url = urljoin(base_url, path)
            try:
                response = await http_get(
                    url,
                    headers=self.headers,
                    timeout=DISCOVERY_TIMEOUT,
                )
                if response.status_code == 200:
                    try:
                        data = response.json()
                        fields = self._extract_fields(data)
                        pagination = self._detect_pagination(data)

                        endpoints.append(EndpointSchema(
                            path=path,
                            method="GET",
                            description="Discovered via probing",
                            response_fields=fields,
                            pagination=pagination,
                        ))
                    except Exception:
                        pass
            except Exception:
                continue

        return endpoints

    def _extract_fields(self, data: Any, max_fields: int = 20) -> List[str]:
        """Extract field names from response data."""
        fields = set()

        if isinstance(data, dict):
            fields.update(data.keys())
            # Check for nested arrays of objects
            for key, value in data.items():
                if isinstance(value, list) and value and isinstance(value[0], dict):
                    fields.update(value[0].keys())
        elif isinstance(data, list) and data and isinstance(data[0], dict):
            fields.update(data[0].keys())

        return sorted(fields)[:max_fields]

    def _detect_pagination(self, data: Any) -> Optional[Dict[str, str]]:
        """Detect pagination pattern from response."""
        if not isinstance(data, dict):
            return None

        # Check for common pagination indicators
        pagination_keys = {
            "next", "nextPage", "next_page", "nextCursor", "next_cursor",
            "offset", "page", "cursor", "total", "totalCount", "total_count",
            "limit", "per_page", "pageSize", "page_size",
        }

        found_keys = set(data.keys()) & pagination_keys

        if "cursor" in found_keys or "nextCursor" in found_keys or "next_cursor" in found_keys:
            return self.PAGINATION_PATTERNS["cursor"]
        elif "offset" in found_keys:
            return self.PAGINATION_PATTERNS["offset"]
        elif "page" in found_keys:
            return self.PAGINATION_PATTERNS["page"]

        return None


# Singleton instance
_schema_discovery: Optional[SchemaDiscovery] = None


def get_schema_discovery(headers: Optional[Dict[str, str]] = None) -> SchemaDiscovery:
    """Get schema discovery instance."""
    global _schema_discovery
    if _schema_discovery is None:
        _schema_discovery = SchemaDiscovery(headers)
    return _schema_discovery
