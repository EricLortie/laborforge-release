from pydantic import BaseModel
from typing import Dict, Any, List, Optional

class ToolMetadata(BaseModel):
    """Tool metadata for configuration and discovery."""
    name: str
    version: str
    description: str
    args_schema: Dict[str, Any]
    when_to_use_prompt: str
    how_to_use_prompt: str
    parallel_safe: bool = False
    ecosystem_required: bool = True
    usage_limits: Optional[Dict[str, Any]] = None 