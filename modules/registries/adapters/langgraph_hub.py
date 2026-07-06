"""
LangGraph Hub Registry Adapter

Fetches workflow templates from LangGraph's official templates repository
and converts them to LaborForge format.

Source: https://github.com/langchain-ai/langgraph-templates
"""
import logging
import time
from typing import Any, Dict, List, Optional
from datetime import datetime, timezone

import httpx

from modules.registries.types import RegistryHealthResult, RegistryHealthStatus
from modules.registries.workflow_base import BaseWorkflowRegistry
from modules.registries.workflow_types import (
    ExternalWorkflowContent,
    ExternalWorkflowMetadata,
    WorkflowRegistryConfig,
    WorkflowRegistrySearchResult,
    WorkflowConversionResult,
)

logger = logging.getLogger(__name__)


# LangGraph template categories based on their repository structure
LANGGRAPH_CATEGORIES = [
    "chatbot",
    "agent",
    "rag",
    "multi-agent",
    "tool-calling",
    "custom",
]


class LangGraphHubAdapter(BaseWorkflowRegistry):
    """
    Adapter for fetching workflows from LangGraph templates.

    The LangGraph templates are stored on GitHub and provide a variety of
    agentic workflow patterns that can be imported and adapted.
    """

    GITHUB_API_BASE = "https://api.github.com"
    REPO_OWNER = "langchain-ai"
    REPO_NAME = "langgraph"
    RAW_CONTENT_BASE = "https://raw.githubusercontent.com/langchain-ai/langgraph/main"
    EXAMPLES_PATH = "examples"  # Path within repository to workflow examples

    def __init__(self, config: WorkflowRegistryConfig):
        super().__init__(config)
        self._client = None
        # Use GitHub token if provided
        self._github_token = config.api_key or config.extra.get("github_token")

    def _get_client(self) -> httpx.AsyncClient:
        """Get or create HTTP client."""
        if self._client is None:
            headers = {
                "Accept": "application/vnd.github.v3+json",
                "User-Agent": "LaborForge-WorkflowRegistry/1.0",
            }
            if self._github_token:
                headers["Authorization"] = f"token {self._github_token}"

            self._client = httpx.AsyncClient(
                headers=headers,
                timeout=30.0,
            )
        return self._client

    async def close(self):
        """Close the HTTP client."""
        if self._client:
            await self._client.aclose()
            self._client = None

    async def health_check(self) -> RegistryHealthResult:
        """Check if GitHub API is accessible."""
        start = time.time()
        try:
            client = self._get_client()
            response = await client.get(
                f"{self.GITHUB_API_BASE}/repos/{self.REPO_OWNER}/{self.REPO_NAME}"
            )
            latency_ms = (time.time() - start) * 1000

            if response.status_code == 200:
                data = response.json()
                return self._make_healthy_result(
                    latency_ms=latency_ms,
                    details={
                        "repo": f"{self.REPO_OWNER}/{self.REPO_NAME}",
                        "stars": data.get("stargazers_count", 0),
                        "last_updated": data.get("pushed_at"),
                    }
                )
            elif response.status_code == 403:
                return self._make_error_result(
                    "GitHub API rate limit exceeded",
                    status=RegistryHealthStatus.DEGRADED,
                )
            else:
                return self._make_error_result(
                    f"GitHub API returned status {response.status_code}"
                )
        except Exception as e:
            return self._make_error_result(str(e))

    async def search(
        self,
        query: str,
        category: Optional[str] = None,
        tags: Optional[List[str]] = None,
        capabilities: Optional[List[str]] = None,
        limit: int = 20,
        offset: int = 0,
    ) -> WorkflowRegistrySearchResult:
        """
        Search for LangGraph templates.

        Since GitHub doesn't have a search API for repo contents,
        we fetch the template index and filter locally.
        """
        try:
            # Fetch template index
            templates = await self._fetch_template_index()

            # Apply filters
            filtered = []
            query_lower = query.lower() if query else ""

            for template in templates:
                # Text search
                if query_lower:
                    name_match = query_lower in template.name.lower()
                    desc_match = template.description and query_lower in template.description.lower()
                    tag_match = any(query_lower in t.lower() for t in template.tags)
                    if not (name_match or desc_match or tag_match):
                        continue

                # Category filter
                if category and template.category != category:
                    continue

                # Tag filter
                if tags:
                    if not any(t in template.tags for t in tags):
                        continue

                # Capability filter
                if capabilities:
                    if not any(c in template.required_capabilities for c in capabilities):
                        continue

                filtered.append(template)

            # Apply pagination
            total = len(filtered)
            paginated = filtered[offset:offset + limit]

            return WorkflowRegistrySearchResult(
                workflows=paginated,
                total_count=total,
                offset=offset,
                limit=limit,
                query=query,
                category=category,
                registry_slug=self.slug,
            )
        except Exception as e:
            logger.error(f"Failed to search LangGraph templates: {e}", exc_info=True)
            return WorkflowRegistrySearchResult(
                workflows=[],
                total_count=0,
                registry_slug=self.slug,
                query=query,
            )

    async def get_workflow(self, workflow_slug: str) -> Optional[ExternalWorkflowContent]:
        """
        Fetch a specific LangGraph example/template.
        """
        try:
            # Try to fetch the example's graph.py, agent.py, or main.py
            example_path = f"{self.EXAMPLES_PATH}/{workflow_slug}"

            # First check if example exists
            client = self._get_client()
            response = await client.get(
                f"{self.GITHUB_API_BASE}/repos/{self.REPO_OWNER}/{self.REPO_NAME}/contents/{example_path}"
            )

            if response.status_code != 200:
                logger.warning(f"Example {workflow_slug} not found in LangGraph Hub")
                return None

            # Fetch README for description
            readme_response = await client.get(
                f"{self.RAW_CONTENT_BASE}/{example_path}/README.md"
            )
            description = ""
            if readme_response.status_code == 200:
                description = self._extract_description(readme_response.text)

            # Fetch main graph definition - try multiple possible filenames
            graph_content = ""
            for filename in ["graph.py", "agent.py", "main.py", "workflow.py"]:
                graph_response = await client.get(
                    f"{self.RAW_CONTENT_BASE}/{example_path}/{filename}"
                )
                if graph_response.status_code == 200:
                    graph_content = graph_response.text
                    break

            # Parse metadata from files
            metadata = self._parse_template_metadata(workflow_slug, description, graph_content)

            # Convert to LaborForge format
            reactflow_def, langgraph_def = self._convert_langgraph_to_laborforge(
                workflow_slug, graph_content, metadata
            )

            return ExternalWorkflowContent(
                slug=workflow_slug,
                name=metadata.get("name", workflow_slug.replace("-", " ").title()),
                description=description,
                category=metadata.get("category", "custom"),
                reactflow_definition=reactflow_def,
                langgraph_definition=langgraph_def,
                input_schema=metadata.get("input_schema", {}),
                output_schema=metadata.get("output_schema", {}),
                required_capabilities=metadata.get("capabilities", []),
                required_node_types=metadata.get("node_types", []),
                tags=metadata.get("tags", []),
                author="LangChain",
                version="1.0.0",
                license="MIT",
                source_url=f"https://github.com/{self.REPO_OWNER}/{self.REPO_NAME}/tree/main/{example_path}",
                registry_slug=self.slug,
                raw_content=graph_content,
            )
        except Exception as e:
            logger.error(f"Failed to fetch LangGraph example {workflow_slug}: {e}", exc_info=True)
            return None

    async def list_categories(self) -> List[str]:
        """List available template categories."""
        return LANGGRAPH_CATEGORIES.copy()

    async def _fetch_template_index(self) -> List[ExternalWorkflowMetadata]:
        """
        Fetch the list of available templates from the repository.
        """
        templates = []

        try:
            client = self._get_client()

            # Get contents of examples directory
            response = await client.get(
                f"{self.GITHUB_API_BASE}/repos/{self.REPO_OWNER}/{self.REPO_NAME}/contents/{self.EXAMPLES_PATH}"
            )

            if response.status_code != 200:
                logger.warning(f"Failed to fetch template index: {response.status_code}")
                return templates

            items = response.json()

            for item in items:
                if item.get("type") == "dir":
                    slug = item["name"]
                    templates.append(ExternalWorkflowMetadata(
                        slug=slug,
                        name=slug.replace("-", " ").title(),
                        description=f"LangGraph template: {slug}",
                        category=self._infer_category(slug),
                        tags=self._infer_tags(slug),
                        registry_slug=self.slug,
                        source_url=item.get("html_url"),
                        author="LangChain",
                    ))

        except Exception as e:
            logger.error(f"Failed to fetch template index: {e}", exc_info=True)

        return templates

    def _infer_category(self, slug: str) -> str:
        """Infer category from template slug."""
        slug_lower = slug.lower()
        if "chatbot" in slug_lower or "chat" in slug_lower:
            return "chatbot"
        elif "agent" in slug_lower:
            return "agent"
        elif "rag" in slug_lower or "retrieval" in slug_lower:
            return "rag"
        elif "multi" in slug_lower:
            return "multi-agent"
        elif "tool" in slug_lower:
            return "tool-calling"
        return "custom"

    def _infer_tags(self, slug: str) -> List[str]:
        """Infer tags from template slug."""
        tags = ["langgraph", "template"]
        slug_lower = slug.lower()

        if "chat" in slug_lower:
            tags.append("chat")
        if "agent" in slug_lower:
            tags.append("agent")
        if "rag" in slug_lower:
            tags.append("rag")
        if "tool" in slug_lower:
            tags.append("tools")
        if "stream" in slug_lower:
            tags.append("streaming")

        return tags

    def _extract_description(self, readme_content: str) -> str:
        """Extract description from README content."""
        lines = readme_content.split("\n")
        description_lines = []

        # Skip title and collect first paragraph
        in_paragraph = False
        for line in lines:
            line = line.strip()
            if line.startswith("#"):
                in_paragraph = True
                continue
            if in_paragraph:
                if not line:
                    if description_lines:
                        break
                    continue
                description_lines.append(line)

        return " ".join(description_lines)[:500] if description_lines else ""

    def _parse_template_metadata(
        self,
        slug: str,
        description: str,
        graph_content: str
    ) -> Dict[str, Any]:
        """Parse metadata from template files."""
        metadata = {
            "name": slug.replace("-", " ").title(),
            "category": self._infer_category(slug),
            "tags": self._infer_tags(slug),
            "capabilities": [],
            "node_types": [],
            "input_schema": {},
            "output_schema": {},
        }

        # Analyze graph.py for capabilities
        if graph_content:
            if "ChatOpenAI" in graph_content or "ChatAnthropic" in graph_content:
                metadata["capabilities"].append("llm.chat")
            if "tool" in graph_content.lower():
                metadata["capabilities"].append("llm.function_calling")
            if "stream" in graph_content.lower():
                metadata["capabilities"].append("llm.streaming")
            if "retriever" in graph_content.lower():
                metadata["capabilities"].append("rag.search")

            # Infer node types from StateGraph usage
            if "StateGraph" in graph_content:
                metadata["node_types"].append("state_graph")
            if "add_node" in graph_content:
                metadata["node_types"].append("custom_node")

        return metadata

    def _convert_langgraph_to_laborforge(
        self,
        slug: str,
        graph_content: str,
        metadata: Dict[str, Any]
    ) -> tuple:
        """
        Convert LangGraph Python code to LaborForge ReactFlow format.

        This is a simplified conversion that creates a placeholder workflow.
        Full conversion would require AST parsing of the Python code.
        """
        # Create a basic ReactFlow definition
        # This is a simplified representation - real conversion would be more complex
        reactflow_def = {
            "nodes": [
                {
                    "id": "start",
                    "type": "manual_trigger",
                    "position": {"x": 100, "y": 100},
                    "data": {
                        "label": "Start",
                        "config": {}
                    }
                },
                {
                    "id": "agent",
                    "type": "agent_call",
                    "position": {"x": 100, "y": 250},
                    "data": {
                        "label": f"{metadata['name']} Agent",
                        "config": {
                            "description": f"Imported from LangGraph template: {slug}",
                            "source_template": slug,
                        }
                    }
                },
                {
                    "id": "end",
                    "type": "log",
                    "position": {"x": 100, "y": 400},
                    "data": {
                        "label": "End",
                        "config": {"message": "Workflow completed"}
                    }
                }
            ],
            "edges": [
                {"id": "e1", "source": "start", "target": "agent"},
                {"id": "e2", "source": "agent", "target": "end"},
            ],
            "viewport": {"x": 0, "y": 0, "zoom": 1}
        }

        langgraph_def = {
            "source_template": slug,
            "source_registry": "langgraph-hub",
            "original_code": graph_content[:5000] if graph_content else "",  # Truncate for storage
            "node_count": len(reactflow_def["nodes"]),
            "edge_count": len(reactflow_def["edges"]),
        }

        return reactflow_def, langgraph_def

    def convert_to_laborforge_format(
        self,
        content: ExternalWorkflowContent
    ) -> WorkflowConversionResult:
        """Convert LangGraph template to LaborForge format."""
        try:
            # The conversion happens in get_workflow already
            # This method provides additional validation

            warnings = []
            unsupported = []

            # Check for unsupported features
            if content.raw_content:
                code = content.raw_content
                if "interrupt" in code.lower():
                    warnings.append("Template uses interrupts - may require manual adaptation")
                if "human" in code.lower():
                    warnings.append("Template may have human-in-the-loop features")

            return WorkflowConversionResult(
                success=True,
                reactflow_definition=content.reactflow_definition,
                langgraph_definition=content.langgraph_definition,
                warnings=warnings,
                unsupported_features=unsupported,
            )
        except Exception as e:
            return WorkflowConversionResult(
                success=False,
                error=str(e),
            )
