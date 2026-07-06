"""
Tool Dependency Resolver

Resolves tool dependencies and ensures all required tools are available.
Handles circular dependency detection and automatic dependency inclusion.
"""

import logging
from typing import List, Set, Dict, Any, Optional
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)


class DependencyResolver:
    """Resolves tool dependencies and validates dependency chains."""
    
    def __init__(self, db_session: Session):
        self.db = db_session
    
    def resolve_dependencies(
        self,
        tool_ids: List[str],
        ecosystem_id: int,
        include_optional: bool = False
    ) -> List[str]:
        """
        Resolve all dependencies for a list of tools.
        
        Automatically includes required dependencies and validates they exist.
        Detects circular dependencies and raises an error if found.
        
        Args:
            tool_ids: List of tool IDs to resolve dependencies for
            ecosystem_id: Ecosystem ID for tool availability checking
            include_optional: If True, include optional dependencies (default: False)
            
        Returns:
            List of tool IDs including dependencies (deduplicated, maintains order)
            
        Raises:
            ValueError: If circular dependency detected or required dependency missing
        """
        # MCP migration: Tool models removed
        
        resolved_tools: List[str] = []
        visited: Set[str] = set()
        visiting: Set[str] = set()  # For cycle detection
        
        def resolve_tool(tool_id: str, depth: int = 0) -> None:
            """Recursively resolve tool dependencies."""
            if tool_id in visiting:
                raise ValueError(
                    f"Circular dependency detected: {tool_id} is part of a dependency cycle. "
                    f"Visiting chain: {visiting}"
                )
            
            if tool_id in visited:
                return  # Already resolved
            
            visiting.add(tool_id)
            
            # Get tool definition
            tool = self.db.query(ToolRegistry).filter(
                ToolRegistry.tool_id == tool_id
            ).first()
            
            if not tool:
                visiting.remove(tool_id)
                logger.warning(f"Tool {tool_id} not found in registry, skipping dependency resolution")
                return
            
            # Check if tool is enabled for ecosystem
            ecosystem_config = self.db.query(EcosystemToolConfig).filter(
                EcosystemToolConfig.ecosystem_id == ecosystem_id,
                EcosystemToolConfig.tool_name == tool_id
            ).first()
            
            if ecosystem_config and not ecosystem_config.is_enabled:
                visiting.remove(tool_id)
                logger.warning(
                    f"Tool {tool_id} is disabled for ecosystem {ecosystem_id}, "
                    "but is required as a dependency. This may cause errors."
                )
            
            # Resolve dependencies recursively
            dependencies = tool.dependencies or []
            if dependencies:
                logger.debug(
                    f"Tool {tool_id} has {len(dependencies)} dependencies: {dependencies}"
                )
                
                for dep_id in dependencies:
                    if isinstance(dep_id, dict):
                        # Handle optional dependencies: {"tool_id": "x", "required": false}
                        dep_tool_id = dep_id.get("tool_id") or dep_id.get("tool")
                        is_required = dep_id.get("required", True)
                    else:
                        dep_tool_id = dep_id
                        is_required = True
                    
                    if not dep_tool_id:
                        continue
                    
                    if is_required or include_optional:
                        try:
                            resolve_tool(dep_tool_id, depth + 1)
                        except ValueError as e:
                            if is_required:
                                raise ValueError(
                                    f"Required dependency {dep_tool_id} for tool {tool_id} "
                                    f"failed to resolve: {e}"
                                )
                            else:
                                logger.debug(f"Optional dependency {dep_tool_id} failed to resolve: {e}")
            
            visiting.remove(tool_id)
            visited.add(tool_id)
            
            # Add tool to resolved list (dependencies first, then tool itself)
            if tool_id not in resolved_tools:
                resolved_tools.append(tool_id)
        
        # Resolve all tools
        for tool_id in tool_ids:
            try:
                resolve_tool(tool_id)
            except ValueError as e:
                logger.error(f"Failed to resolve dependencies for {tool_id}: {e}")
                raise
        
        logger.info(
            f"Resolved {len(tool_ids)} tools to {len(resolved_tools)} tools "
            f"(added {len(resolved_tools) - len(tool_ids)} dependencies)"
        )
        
        return resolved_tools
    
    def validate_dependencies(
        self,
        tool_id: str,
        ecosystem_id: int
    ) -> Dict[str, Any]:
        """
        Validate that all dependencies for a tool are available and enabled.
        
        Args:
            tool_id: Tool ID to validate
            ecosystem_id: Ecosystem ID for availability checking
            
        Returns:
            Dict with validation results:
                {
                    "valid": bool,
                    "missing_dependencies": List[str],
                    "disabled_dependencies": List[str],
                    "circular_dependencies": List[str]
                }
        """
        # MCP migration: Tool models removed
        
        result = {
            "valid": True,
            "missing_dependencies": [],
            "disabled_dependencies": [],
            "circular_dependencies": []
        }
        
        tool = self.db.query(ToolRegistry).filter(
            ToolRegistry.tool_id == tool_id
        ).first()
        
        if not tool:
            result["valid"] = False
            result["missing_dependencies"].append(tool_id)
            return result
        
        dependencies = tool.dependencies or []
        visited: Set[str] = set()
        
        def check_dependency(dep_id: str, path: List[str]) -> None:
            """Check if dependency is available."""
            if dep_id in path:
                result["circular_dependencies"].append(" -> ".join(path + [dep_id]))
                result["valid"] = False
                return
            
            if dep_id in visited:
                return
            
            visited.add(dep_id)
            
            # Check if dependency exists
            dep_tool = self.db.query(ToolRegistry).filter(
                ToolRegistry.tool_id == dep_id
            ).first()
            
            if not dep_tool:
                result["missing_dependencies"].append(dep_id)
                result["valid"] = False
                return
            
            # Check if dependency is enabled for ecosystem
            dep_config = self.db.query(EcosystemToolConfig).filter(
                EcosystemToolConfig.ecosystem_id == ecosystem_id,
                EcosystemToolConfig.tool_name == dep_id
            ).first()
            
            if dep_config and not dep_config.is_enabled:
                result["disabled_dependencies"].append(dep_id)
                result["valid"] = False
            
            # Recursively check nested dependencies
            nested_deps = dep_tool.dependencies or []
            for nested_dep in nested_deps:
                if isinstance(nested_dep, dict):
                    nested_dep_id = nested_dep.get("tool_id") or nested_dep.get("tool")
                else:
                    nested_dep_id = nested_dep
                
                if nested_dep_id:
                    check_dependency(nested_dep_id, path + [dep_id])
        
        for dep in dependencies:
            if isinstance(dep, dict):
                dep_id = dep.get("tool_id") or dep.get("tool")
            else:
                dep_id = dep
            
            if dep_id:
                check_dependency(dep_id, [tool_id])
        
        return result
    
    def get_dependency_tree(
        self,
        tool_id: str,
        max_depth: int = 10
    ) -> Dict[str, Any]:
        """
        Get the full dependency tree for a tool.
        
        Args:
            tool_id: Tool ID
            max_depth: Maximum depth to traverse (prevents infinite loops)
            
        Returns:
            Dict representing the dependency tree
        """
        # MCP migration: Tool models removed
        
        def build_tree(tid: str, depth: int = 0) -> Optional[Dict[str, Any]]:
            if depth > max_depth:
                logger.warning(f"Max depth {max_depth} reached for tool {tid}")
                return None
            
            tool = self.db.query(ToolRegistry).filter(
                ToolRegistry.tool_id == tid
            ).first()
            
            if not tool:
                return None
            
            tree = {
                "tool_id": tid,
                "name": tool.name,
                "dependencies": []
            }
            
            dependencies = tool.dependencies or []
            for dep in dependencies:
                if isinstance(dep, dict):
                    dep_id = dep.get("tool_id") or dep.get("tool")
                else:
                    dep_id = dep
                
                if dep_id:
                    dep_tree = build_tree(dep_id, depth + 1)
                    if dep_tree:
                        tree["dependencies"].append(dep_tree)
            
            return tree
        
        return build_tree(tool_id) or {}


# Singleton instance (per database session)
_resolver_instances: Dict[int, DependencyResolver] = {}


def get_dependency_resolver(db_session: Session) -> DependencyResolver:
    """Get dependency resolver instance for a database session."""
    # Use session ID as key (simple approach)
    session_id = id(db_session)
    if session_id not in _resolver_instances:
        _resolver_instances[session_id] = DependencyResolver(db_session)
    return _resolver_instances[session_id]


