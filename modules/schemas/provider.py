from pydantic import BaseModel, Field
from typing import Dict, Any, Optional, List

class ProviderConfig(BaseModel):
    """Provider configuration schema."""
    provider_name: str
    client_class: str
    chat_model: str
    embedding_model: Optional[str] = None
    reasoning_model: Optional[str] = None
    capabilities: Dict[str, Any] = Field(default_factory=dict)
    custom_config: Dict[str, Any] = Field(default_factory=dict) 