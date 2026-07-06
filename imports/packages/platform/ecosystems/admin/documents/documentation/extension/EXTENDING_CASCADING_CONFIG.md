# 6. Cascading Configuration Deep Dive

**Audience:** Operator + contributor  
**Status:** Shipped reference (verify paths against IMPORT_PACKAGE_SYSTEM.md)  
**Part of:** [Platform Extension Guide](../PLATFORM_EXTENSION_GUIDE.md) hub  

## 6. Cascading Configuration Deep Dive

The cascading config system is central to LaborForge's multi-tenant architecture.

### Resolution Order

```
1. Entity-specific (agent, user)
     ↓
2. Ecosystem-specific
     ↓
3. Admin ecosystem (ID 1) - cascades to all
     ↓
4. System defaults (hardcoded)
```

### How It Works

**CascadingConfigManager** (`modules/cascading_config.py`):

```python
class CascadingConfigManager:
    """Manages cascading configuration across ecosystems."""

    def get_setting(self, ecosystem_id: int, key: str) -> Any:
        """
        Get a setting with cascading resolution.

        Args:
            ecosystem_id: Target ecosystem
            key: Dot-notation key (e.g., "model_config.text_generation.provider")

        Resolution:
            1. Check ecosystem-specific setting
            2. Check admin ecosystem (if not already admin)
            3. Return None (caller handles default)
        """
        # Check ecosystem-specific
        setting = self._get_ecosystem_setting(ecosystem_id, key)
        if setting is not None:
            return setting

        # Cascade from admin
        if ecosystem_id != ADMIN_ECOSYSTEM_ID:
            admin_setting = self._get_ecosystem_setting(ADMIN_ECOSYSTEM_ID, key)
            if admin_setting is not None:
                return admin_setting

        return None
```

### Common Cascading Patterns

**1. Model Configuration**:
```yaml
# Admin ecosystem defines defaults
model_config:
  text_generation:
    provider: openrouter
    model: anthropic/claude-3-sonnet

# Other ecosystems inherit, or override:
model_config:
  text_generation:
    provider: openai  # Override provider
    model: gpt-4      # Override model
```

**2. Feature Flags**:
```yaml
# Admin ecosystem
settings:
  feature_flags:
    voice_enabled: false        # Disabled globally
    memory_extraction: true     # Enabled globally

# Ecosystem override
settings:
  feature_flags:
    voice_enabled: true         # Enable for this ecosystem
```

**3. Tool Availability**:
```yaml
# Admin ecosystem - system-wide tools
default_tools:
  - save_agent_memory
  - recall_agent_memory

system_agent_default_tools:
  - get_system_stats
  - trigger_job

# Ecosystem can add more
default_tools:
  - custom_ecosystem_tool
```

### Creating Cascading Settings

When adding new features, follow this pattern:

1. **Define in admin ecosystem** with sensible defaults
2. **Allow ecosystem override** via `ecosystem.yaml` or API
3. **Use CascadingConfigManager** to resolve at runtime

```python
# Example: Getting a cascading setting
from modules.cascading_config import CascadingConfigManager

config = CascadingConfigManager()

# This will cascade: ecosystem → admin → None
voice_enabled = config.get_setting(
    ecosystem_id=current_ecosystem_id,
    key="feature_flags.voice_enabled"
)

# Apply default if not configured anywhere
if voice_enabled is None:
    voice_enabled = False  # System default
```

---
