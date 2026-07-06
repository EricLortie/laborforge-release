"""
Utility modules for LaborForge.

This package contains utility functions and classes used across the application.

Note: This package coexists with modules/utils.py. Functions from utils.py
are re-exported here for backward compatibility.
"""

import sys
import importlib.util
import os
import yaml
from typing import Any, Dict

# Import resource reference functions from this package
from .resource_reference import (
    ResourceReference,
    get_resource_display_name,
    build_resource_url,
    create_resource_reference,
    enrich_event_with_resource_refs,
    get_event_display_name,
)

# Import functions from the parent utils.py module file
# We need to import it as a separate module to avoid circular imports
_parent_dir = os.path.dirname(os.path.dirname(__file__))
_parent_utils_path = os.path.join(_parent_dir, 'utils.py')

if os.path.exists(_parent_utils_path):
    spec = importlib.util.spec_from_file_location("_parent_utils_module", _parent_utils_path)
    if spec and spec.loader:
        _parent_utils = importlib.util.module_from_spec(spec)
        sys.modules['_parent_utils_module'] = _parent_utils
        spec.loader.exec_module(_parent_utils)
        
        # Re-export functions from parent utils.py
        get_embedding = _parent_utils.get_embedding
        init_vector_store = _parent_utils.init_vector_store
        extract_provider_from_model = _parent_utils.extract_provider_from_model
        get_default_model = _parent_utils.get_default_model
        load_content = _parent_utils.load_content
        # Common utilities
        utcnow = _parent_utils.utcnow
        safe_str = _parent_utils.safe_str
        safe_int = _parent_utils.safe_int
        safe_int_env = _parent_utils.safe_int_env
        safe_image_url = _parent_utils.safe_image_url
        parse_time_range = _parent_utils.parse_time_range
        parse_csv_list = _parent_utils.parse_csv_list
        format_display_name = _parent_utils.format_display_name
        clip = _parent_utils.clip
        # Legacy config helpers (some tests/scripts still rely on these)
        # Note: the platform has moved to DB-backed settings, but we keep a tiny file-based shim.
        load_config = getattr(_parent_utils, "load_config", None)
        save_config = getattr(_parent_utils, "save_config", None)
        # Re-export classes
        ProviderConfig = _parent_utils.ProviderConfig
        ModelInfo = _parent_utils.ModelInfo
        DatabaseConfig = _parent_utils.DatabaseConfig
        APISettings = _parent_utils.APISettings
        ContentSettings = _parent_utils.ContentSettings
        TasksConfig = _parent_utils.TasksConfig
        AgentDefaults = _parent_utils.AgentDefaults
        UIConfig = _parent_utils.UIConfig
        LoggingConfig = _parent_utils.LoggingConfig
        FeaturesConfig = _parent_utils.FeaturesConfig
        LocalDevConfig = _parent_utils.LocalDevConfig
        ProviderSettings = _parent_utils.ProviderSettings
        Settings = _parent_utils.Settings
    else:
        # Fallback: raise error if we can't load
        raise ImportError(f"Could not load parent utils.py from {_parent_utils_path}")
else:
    # Fallback: define stubs if file doesn't exist
    def get_embedding(*args, **kwargs):
        raise ImportError("get_embedding not available - utils.py not found")
    def init_vector_store(*args, **kwargs):
        raise ImportError("init_vector_store not available - utils.py not found")

def _settings_yaml_path() -> str:
    # /app/modules/utils/__init__.py -> /app/modules -> /app
    root_dir = os.path.dirname(os.path.dirname(os.path.dirname(__file__)))
    return os.path.join(root_dir, "config", "settings.yaml")


def load_config() -> Dict[str, Any]:
    """
    Legacy config loader for tests and older scripts.

    Returns the parsed `config/settings.yaml` dict, or {} if missing/unreadable.
    """
    path = _settings_yaml_path()
    if not os.path.exists(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_config(cfg: Dict[str, Any]) -> bool:
    """
    Legacy config writer for tests and older scripts.

    Writes to `config/settings.yaml`. Returns True on success.
    """
    path = _settings_yaml_path()
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            yaml.safe_dump(cfg or {}, f, sort_keys=False)
        return True
    except Exception:
        return False

__all__ = [
    # Resource reference functions
    'ResourceReference',
    'get_resource_display_name',
    'build_resource_url',
    'create_resource_reference',
    'enrich_event_with_resource_refs',
    'get_event_display_name',
    # Functions from parent utils.py
    'get_embedding',
    'init_vector_store',
    'extract_provider_from_model',
    'get_default_model',
    'load_content',
    'load_config',
    'save_config',
    # Common utilities
    'utcnow',
    'safe_str',
    'safe_int',
    'safe_int_env',
    'safe_image_url',
    'parse_time_range',
    'parse_csv_list',
    'format_display_name',
    'clip',
    # Classes from parent utils.py
    'ProviderConfig',
    'ModelInfo',
    'DatabaseConfig',
    'APISettings',
    'ContentSettings',
    'TasksConfig',
    'AgentDefaults',
    'UIConfig',
    'LoggingConfig',
    'FeaturesConfig',
    'LocalDevConfig',
    'ProviderSettings',
    'Settings',
]

