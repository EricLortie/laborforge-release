"""
MCP External Sources Adapters

Adapters for fetching MCP server information from external sources:
- GitHub: Official MCP repository and community servers
- npm: @modelcontextprotocol packages
- Web Search: Via Tavily or web scraping

These adapters are used by the admin agent's discovery workflow
to populate and update the MCP Server Registry.
"""

import logging
import re
import json
from typing import List, Dict, Any, Optional
from dataclasses import dataclass
from datetime import datetime

from modules.utils import format_display_name

logger = logging.getLogger(__name__)


@dataclass
class DiscoveredServer:
    """Represents a discovered MCP server from an external source."""
    registry_id: str
    name: str
    display_name: str
    description: Optional[str]
    source_type: str  # official, community, discovered
    source_url: str
    source_registry: str  # github, npm, web
    install_type: str  # npm, uvx, docker, http
    install_command: Optional[str]
    docker_image: Optional[str]
    transport_type: str
    required_secrets: List[Dict]
    categories: List[str]
    tags: List[str]
    is_official: bool
    popularity_score: int


class GitHubSourceAdapter:
    """
    Adapter for discovering MCP servers from GitHub.
    
    Sources:
    - Official MCP repository: github.com/modelcontextprotocol/servers
    - Community servers with "mcp-server" topic
    """
    
    def __init__(self, github_token: Optional[str] = None):
        """
        Initialize the GitHub adapter.
        
        Args:
            github_token: Optional GitHub personal access token for higher rate limits
        """
        self.github_token = github_token
        self.api_base = "https://api.github.com"
    
    def _get_headers(self) -> Dict[str, str]:
        """Get headers for GitHub API requests."""
        headers = {
            "Accept": "application/vnd.github.v3+json",
            "User-Agent": "LaborForge-MCP-Discovery"
        }
        if self.github_token:
            headers["Authorization"] = f"token {self.github_token}"
        return headers
    
    async def fetch_official_servers(self) -> List[DiscoveredServer]:
        """
        Fetch servers from the official MCP repository.
        
        Returns:
            List of discovered servers from modelcontextprotocol/servers
        """
        import httpx
        
        servers = []
        
        try:
            async with httpx.AsyncClient() as client:
                # Fetch README or package list from official repo
                response = await client.get(
                    f"{self.api_base}/repos/modelcontextprotocol/servers/contents/src",
                    headers=self._get_headers()
                )
                
                if response.status_code != 200:
                    logger.warning(f"Failed to fetch official MCP servers: {response.status_code}")
                    return servers
                
                contents = response.json()
                
                for item in contents:
                    if item.get("type") == "dir":
                        server_name = item["name"]
                        
                        # Try to get package.json for more info
                        pkg_response = await client.get(
                            f"{self.api_base}/repos/modelcontextprotocol/servers/contents/src/{server_name}/package.json",
                            headers=self._get_headers()
                        )
                        
                        description = None
                        if pkg_response.status_code == 200:
                            import base64
                            pkg_content = pkg_response.json()
                            pkg_data = json.loads(base64.b64decode(pkg_content["content"]).decode())
                            description = pkg_data.get("description")
                        
                        server = DiscoveredServer(
                            registry_id=f"official:{server_name}",
                            name=server_name,
                            display_name=self._format_display_name(server_name),
                            description=description,
                            source_type="official",
                            source_url=f"https://github.com/modelcontextprotocol/servers/tree/main/src/{server_name}",
                            source_registry="github",
                            install_type="npm",
                            install_command=f"npx -y @modelcontextprotocol/server-{server_name}",
                            docker_image=None,
                            transport_type="stdio",
                            required_secrets=self._infer_required_secrets(server_name),
                            categories=self._infer_categories(server_name),
                            tags=[server_name],
                            is_official=True,
                            popularity_score=100  # Official servers get high score
                        )
                        servers.append(server)
                        
        except Exception as e:
            logger.error(f"Error fetching official MCP servers: {e}")
        
        return servers
    
    async def search_community_servers(self, max_results: int = 50) -> List[DiscoveredServer]:
        """
        Search for community MCP servers on GitHub.
        
        Searches for repositories with "mcp-server" or "model-context-protocol" topics.
        
        Returns:
            List of discovered community servers
        """
        import httpx
        
        servers = []
        
        try:
            async with httpx.AsyncClient() as client:
                # Search for MCP-related repositories
                queries = [
                    "mcp-server in:name,description",
                    "topic:mcp-server",
                    "topic:model-context-protocol",
                    "model context protocol server"
                ]
                
                seen_repos = set()
                
                for query in queries:
                    if len(servers) >= max_results:
                        break
                    
                    response = await client.get(
                        f"{self.api_base}/search/repositories",
                        params={
                            "q": query,
                            "sort": "stars",
                            "per_page": min(30, max_results - len(servers))
                        },
                        headers=self._get_headers()
                    )
                    
                    if response.status_code != 200:
                        logger.warning(f"GitHub search failed: {response.status_code}")
                        continue
                    
                    data = response.json()
                    
                    for repo in data.get("items", []):
                        full_name = repo["full_name"]
                        if full_name in seen_repos:
                            continue
                        seen_repos.add(full_name)
                        
                        # Skip official repos
                        if full_name and "modelcontextprotocol" in full_name.lower():
                            continue
                        
                        server = DiscoveredServer(
                            registry_id=f"github:{full_name.replace('/', ':')}",
                            name=repo["name"],
                            display_name=self._format_display_name(repo["name"]),
                            description=repo.get("description"),
                            source_type="community",
                            source_url=repo["html_url"],
                            source_registry="github",
                            install_type=self._infer_install_type(repo),
                            install_command=None,  # Need to parse README
                            docker_image=None,
                            transport_type="stdio",
                            required_secrets=[],
                            categories=self._infer_categories(repo["name"]),
                            tags=repo.get("topics", []),
                            is_official=False,
                            popularity_score=repo.get("stargazers_count", 0)
                        )
                        servers.append(server)
                        
        except Exception as e:
            logger.error(f"Error searching community MCP servers: {e}")
        
        return servers
    
    def _format_display_name(self, name: str) -> str:
        """Format a repository name into a display name."""
        return format_display_name(name, remove_prefixes=True)
    
    def _infer_install_type(self, repo: Dict) -> str:
        """Infer the installation type from repo metadata."""
        language = repo.get("language", "").lower()
        if language in ["typescript", "javascript"]:
            return "npm"
        elif language == "python":
            return "uvx"
        elif "docker" in str(repo.get("topics", [])).lower():
            return "docker"
        return "npm"  # Default
    
    def _infer_required_secrets(self, server_name: str) -> List[Dict]:
        """Infer required secrets based on server name."""
        secrets_map = {
            "github": [{"name": "GITHUB_TOKEN", "description": "GitHub Personal Access Token", "required": True}],
            "gitlab": [{"name": "GITLAB_TOKEN", "description": "GitLab Personal Access Token", "required": True}],
            "postgres": [{"name": "DATABASE_URL", "description": "PostgreSQL connection string", "required": True}],
            "mysql": [{"name": "DATABASE_URL", "description": "MySQL connection string", "required": True}],
            "slack": [{"name": "SLACK_TOKEN", "description": "Slack Bot Token", "required": True}],
            "notion": [{"name": "NOTION_TOKEN", "description": "Notion API Key", "required": True}],
            "google": [{"name": "GOOGLE_API_KEY", "description": "Google API Key", "required": True}],
            "openai": [{"name": "OPENAI_API_KEY", "description": "OpenAI API Key", "required": True}],
        }
        
        for key, secrets in secrets_map.items():
            if key in server_name.lower():
                return secrets
        
        return []
    
    def _infer_categories(self, server_name: str) -> List[str]:
        """Infer categories based on server name."""
        category_map = {
            "github": ["source-control", "code"],
            "gitlab": ["source-control", "code"],
            "git": ["source-control", "code"],
            "postgres": ["database"],
            "mysql": ["database"],
            "sqlite": ["database"],
            "redis": ["database", "cache"],
            "slack": ["communication", "productivity"],
            "discord": ["communication"],
            "notion": ["productivity", "documentation"],
            "jira": ["project-management"],
            "linear": ["project-management"],
            "google": ["productivity", "cloud"],
            "aws": ["cloud", "infrastructure"],
            "kubernetes": ["infrastructure", "devops"],
            "docker": ["infrastructure", "devops"],
            "web": ["web", "scraping"],
            "browser": ["web", "automation"],
            "file": ["filesystem"],
            "memory": ["memory", "context"],
        }
        
        categories = []
        for key, cats in category_map.items():
            if key in server_name.lower():
                categories.extend(cats)
        
        return list(set(categories)) if categories else ["general"]


class NPMSourceAdapter:
    """
    Adapter for discovering MCP servers from npm registry.
    
    Searches for packages in the @modelcontextprotocol scope
    and other MCP-related packages.
    """
    
    def __init__(self):
        self.registry_url = "https://registry.npmjs.org"
    
    async def fetch_official_packages(self) -> List[DiscoveredServer]:
        """
        Fetch packages from the @modelcontextprotocol npm scope.
        
        Returns:
            List of discovered servers from npm
        """
        import httpx
        
        servers = []
        
        try:
            async with httpx.AsyncClient() as client:
                # Search for @modelcontextprotocol packages
                response = await client.get(
                    f"{self.registry_url}/-/v1/search",
                    params={
                        "text": "scope:modelcontextprotocol",
                        "size": 100
                    }
                )
                
                if response.status_code != 200:
                    logger.warning(f"npm search failed: {response.status_code}")
                    return servers
                
                data = response.json()
                
                for pkg in data.get("objects", []):
                    package = pkg.get("package", {})
                    name = package.get("name", "")
                    
                    # Only include server packages
                    if not name.startswith("@modelcontextprotocol/server-"):
                        continue
                    
                    short_name = name.replace("@modelcontextprotocol/server-", "")
                    
                    server = DiscoveredServer(
                        registry_id=f"npm:{name}",
                        name=short_name,
                        display_name=self._format_display_name(short_name),
                        description=package.get("description"),
                        source_type="official",
                        source_url=f"https://www.npmjs.com/package/{name}",
                        source_registry="npm",
                        install_type="npm",
                        install_command=f"npx -y {name}",
                        docker_image=None,
                        transport_type="stdio",
                        required_secrets=[],
                        categories=[],
                        tags=package.get("keywords", []),
                        is_official=True,
                        popularity_score=pkg.get("score", {}).get("final", 0) * 100
                    )
                    servers.append(server)
                    
        except Exception as e:
            logger.error(f"Error fetching npm MCP packages: {e}")
        
        return servers
    
    async def search_mcp_packages(self, max_results: int = 50) -> List[DiscoveredServer]:
        """
        Search for MCP-related packages on npm.
        
        Returns:
            List of discovered MCP servers
        """
        import httpx
        
        servers = []
        
        try:
            async with httpx.AsyncClient() as client:
                response = await client.get(
                    f"{self.registry_url}/-/v1/search",
                    params={
                        "text": "mcp server model context protocol",
                        "size": max_results
                    }
                )
                
                if response.status_code != 200:
                    return servers
                
                data = response.json()
                
                for pkg in data.get("objects", []):
                    package = pkg.get("package", {})
                    name = package.get("name", "")
                    
                    # Skip official packages (handled separately)
                    if "@modelcontextprotocol" in name:
                        continue
                    
                    # Check if it's likely an MCP server
                    keywords = package.get("keywords", [])
                    description = package.get("description", "").lower()
                    
                    if not any(kw in ["mcp", "model-context-protocol", "mcp-server"] for kw in keywords):
                        if "mcp" not in description and "model context protocol" not in description:
                            continue
                    
                    server = DiscoveredServer(
                        registry_id=f"npm:{name}",
                        name=name,
                        display_name=self._format_display_name(name),
                        description=package.get("description"),
                        source_type="community",
                        source_url=f"https://www.npmjs.com/package/{name}",
                        source_registry="npm",
                        install_type="npm",
                        install_command=f"npx -y {name}",
                        docker_image=None,
                        transport_type="stdio",
                        required_secrets=[],
                        categories=[],
                        tags=keywords,
                        is_official=False,
                        popularity_score=int(pkg.get("score", {}).get("final", 0) * 100)
                    )
                    servers.append(server)
                    
        except Exception as e:
            logger.error(f"Error searching npm MCP packages: {e}")
        
        return servers
    
    def _format_display_name(self, name: str) -> str:
        """Format a package name into a display name."""
        return format_display_name(name, remove_prefixes=True, remove_npm_scope=True)


class WebSearchAdapter:
    """
    Adapter for discovering MCP servers via web search.
    
    Uses Tavily API for web search to find MCP servers
    mentioned on blogs, documentation, and other sites.
    """
    
    def __init__(self, tavily_api_key: Optional[str] = None):
        """
        Initialize the web search adapter.
        
        Args:
            tavily_api_key: Tavily API key for search
        """
        self.tavily_api_key = tavily_api_key
    
    async def search_mcp_servers(
        self,
        query: Optional[str] = None,
        max_results: int = 20
    ) -> List[DiscoveredServer]:
        """
        Search the web for MCP servers.
        
        Args:
            query: Optional specific query (defaults to general MCP server search)
            max_results: Maximum results to return
            
        Returns:
            List of discovered servers from web search
        """
        if not self.tavily_api_key:
            logger.warning("Tavily API key not configured, skipping web search")
            return []
        
        import httpx
        
        servers = []
        search_query = query or "MCP Model Context Protocol server integration tool"
        
        try:
            async with httpx.AsyncClient() as client:
                response = await client.post(
                    "https://api.tavily.com/search",
                    json={
                        "api_key": self.tavily_api_key,
                        "query": search_query,
                        "search_depth": "advanced",
                        "max_results": max_results,
                        "include_domains": [
                            "github.com",
                            "npmjs.com",
                            "pypi.org",
                            "modelcontextprotocol.io"
                        ]
                    }
                )
                
                if response.status_code != 200:
                    logger.warning(f"Tavily search failed: {response.status_code}")
                    return servers
                
                data = response.json()
                
                for result in data.get("results", []):
                    url = result.get("url", "")
                    title = result.get("title", "")
                    content = result.get("content", "")
                    
                    # Extract server info from search result
                    server = self._parse_search_result(url, title, content)
                    if server:
                        servers.append(server)
                        
        except Exception as e:
            logger.error(f"Error in web search for MCP servers: {e}")
        
        return servers
    
    def _parse_search_result(
        self,
        url: str,
        title: str,
        content: str
    ) -> Optional[DiscoveredServer]:
        """Parse a search result into a discovered server."""
        # Extract GitHub repos
        github_match = re.search(r"github\.com/([^/]+)/([^/\s]+)", url)
        if github_match:
            owner = github_match.group(1)
            repo = github_match.group(2)
            
            return DiscoveredServer(
                registry_id=f"web:github:{owner}:{repo}",
                name=repo,
                display_name=title or repo,
                description=content[:500] if content else None,
                source_type="discovered",
                source_url=url,
                source_registry="web",
                install_type="npm",  # Default assumption
                install_command=None,
                docker_image=None,
                transport_type="stdio",
                required_secrets=[],
                categories=["discovered"],
                tags=["mcp", "discovered"],
                is_official=False,
                popularity_score=10
            )
        
        # Extract npm packages
        npm_match = re.search(r"npmjs\.com/package/([^/\s]+)", url)
        if npm_match:
            package_name = npm_match.group(1)
            
            return DiscoveredServer(
                registry_id=f"web:npm:{package_name}",
                name=package_name,
                display_name=title or package_name,
                description=content[:500] if content else None,
                source_type="discovered",
                source_url=url,
                source_registry="web",
                install_type="npm",
                install_command=f"npx -y {package_name}",
                docker_image=None,
                transport_type="stdio",
                required_secrets=[],
                categories=["discovered"],
                tags=["mcp", "npm", "discovered"],
                is_official=False,
                popularity_score=10
            )
        
        return None


class MCPServerDiscoveryAggregator:
    """
    Aggregates results from all MCP server discovery sources.
    
    Usage:
        aggregator = MCPServerDiscoveryAggregator(
            github_token="...",
            tavily_api_key="..."
        )
        servers = await aggregator.discover_all()
    """
    
    def __init__(
        self,
        github_token: Optional[str] = None,
        tavily_api_key: Optional[str] = None
    ):
        self.github_adapter = GitHubSourceAdapter(github_token)
        self.npm_adapter = NPMSourceAdapter()
        self.web_adapter = WebSearchAdapter(tavily_api_key)
    
    async def discover_all(
        self,
        include_community: bool = True,
        include_web_search: bool = True,
        max_community: int = 50,
        max_web: int = 20
    ) -> List[DiscoveredServer]:
        """
        Discover MCP servers from all sources.
        
        Args:
            include_community: Include community servers from GitHub
            include_web_search: Include web search results
            max_community: Maximum community servers to fetch
            max_web: Maximum web search results
            
        Returns:
            Deduplicated list of discovered servers
        """
        all_servers = []
        seen_ids = set()
        
        # 1. Official GitHub servers (highest priority)
        logger.info("Fetching official MCP servers from GitHub...")
        official_github = await self.github_adapter.fetch_official_servers()
        for server in official_github:
            if server.registry_id not in seen_ids:
                seen_ids.add(server.registry_id)
                all_servers.append(server)
        
        # 2. Official npm packages
        logger.info("Fetching official MCP packages from npm...")
        official_npm = await self.npm_adapter.fetch_official_packages()
        for server in official_npm:
            # Dedupe against GitHub (prefer GitHub source)
            if server.registry_id not in seen_ids and server.name not in [s.name for s in all_servers]:
                seen_ids.add(server.registry_id)
                all_servers.append(server)
        
        # 3. Community servers from GitHub
        if include_community:
            logger.info("Searching for community MCP servers on GitHub...")
            community_github = await self.github_adapter.search_community_servers(max_community)
            for server in community_github:
                if server.registry_id not in seen_ids:
                    seen_ids.add(server.registry_id)
                    all_servers.append(server)
        
        # 4. Community npm packages
        if include_community:
            logger.info("Searching for community MCP packages on npm...")
            community_npm = await self.npm_adapter.search_mcp_packages(max_community)
            for server in community_npm:
                if server.registry_id not in seen_ids:
                    seen_ids.add(server.registry_id)
                    all_servers.append(server)
        
        # 5. Web search
        if include_web_search:
            logger.info("Searching web for MCP servers...")
            web_servers = await self.web_adapter.search_mcp_servers(max_results=max_web)
            for server in web_servers:
                if server.registry_id not in seen_ids:
                    seen_ids.add(server.registry_id)
                    all_servers.append(server)
        
        logger.info(f"Discovered {len(all_servers)} unique MCP servers")
        return all_servers
    
    async def discover_by_category(
        self,
        category: str,
        max_results: int = 20
    ) -> List[DiscoveredServer]:
        """
        Search for MCP servers by category.
        
        Args:
            category: Category to search for (e.g., "database", "source-control")
            max_results: Maximum results
            
        Returns:
            List of discovered servers matching the category
        """
        # Use web search with category-specific query
        query = f"MCP Model Context Protocol {category} server tool"
        return await self.web_adapter.search_mcp_servers(query=query, max_results=max_results)

