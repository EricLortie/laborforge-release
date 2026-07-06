from pydantic import BaseModel, Field
from typing import Dict, Any, Optional, List

class AgentConfig(BaseModel):
    """Agent configuration schema."""
    agent_id: int
    name: str
    provider: Optional[str] = None
    model: Optional[str] = None
    tools: List[str] = Field(default_factory=list)
    temperature: Optional[float] = None
    max_iterations: int = 3
    ecosystem_id: int 