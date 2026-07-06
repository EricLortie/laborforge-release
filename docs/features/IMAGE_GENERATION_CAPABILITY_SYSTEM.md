# Image Generation Capability System

**Status**: ✅ Implemented  
**Last Updated**: 2025-10-30  
**Related**: `modules/providers/`, `modules/workflows/nodes/ai_services.py`, `frontend/src/components/CapabilityModelSelector.tsx`

---

## Overview

LaborForge supports AI image generation through a unified capability system that works across multiple providers (OpenRouter, OpenAI, Gemini). The system enables:

1. **Dynamic Model Discovery**: Automatically detects image generation models from provider APIs
2. **Capability-Based Filtering**: UI filters models by `image_generation` capability
3. **Workflow Integration**: `ImageGenerationNode` for LangGraph workflows
4. **Provider Abstraction**: Works with any provider that supports image generation

---

## Architecture

### 1. Capability Detection (Provider Layer)

Each provider implements `list_models()` to return models with their capabilities. Image generation models are identified by:

#### **OpenRouter** (`modules/providers/openrouter.py`)
- **Detection Method**: Checks `architecture.output_modalities` for `"image"`
- **Capability Tags**: `image_generation`, `text-to-image`, `multimodal`
- **Example Models**: 
  - `black-forest-labs/flux-1-schnell-free`
  - `black-forest-labs/flux-1.1-pro`
  - `openai/dall-e-3`

```python
outputs = set(arch.get("output_modalities") or [])
if "image" in outputs:
    capabilities.extend(["image_generation", "text-to-image", "multimodal"])
```

#### **OpenAI** (`modules/providers/openai.py`)
- **Detection Method**: Model name pattern matching (`dall-e` in model ID)
- **Capability Tags**: `image_generation`
- **Example Models**: `dall-e-2`, `dall-e-3`

```python
if 'dall-e' in model.id.lower():
    capabilities.append('image_generation')
```

#### **Gemini** (`modules/providers/gemini_direct.py`)
- **Detection Method**: Model name pattern matching (`imagen` or `image-generation`)
- **Capability Tags**: `image_generation`, `text-to-image`
- **Example Models**: `imagen-4.0-generate-001`, `gemini-2.0-flash-exp-image-generation`
- **Output Types**: Returns `["image"]` instead of `["text"]`

```python
if 'imagen' in model_name_lower or 'image-generation' in model_name_lower:
    capabilities.append("image_generation")
    capabilities.append("text-to-image")
    if "text_generation" in capabilities:
        capabilities.remove("text_generation")  # Imagen doesn't do text
```

#### **Ollama** (`modules/providers/ollama.py`)
- **Status**: ❌ Does not support image generation
- **Note**: Ollama is a local LLM runner; image generation models are not available

---

### 2. API Endpoint (Backend)

**Endpoint**: `GET /api/settings/capabilities/{capability}/providers/{provider}/models`

**Example**: `GET /api/settings/capabilities/image_generation/providers/openrouter/models`

**Implementation** (`modules/api/settings.py:2098`):
1. Calls provider's `list_models()`
2. Filters by capability using `capability_mapping`
3. Returns only models with matching capabilities

**Capability Mapping**:
```python
capability_mapping = {
    "image_generation": ["image-generation", "text-to-image", "image_generation"],
    # ... other capabilities
}
```

---

### 3. Frontend UI (Model Configuration)

**Component**: `CapabilityModelSelector` (`frontend/src/components/CapabilityModelSelector.tsx`)

**Flow**:
1. User selects provider (e.g., OpenRouter)
2. Component calls `/api/settings/capabilities/image_generation/providers/openrouter/models`
3. Dropdown populates with only image generation models
4. User selects model (e.g., `openrouter:black-forest-labs/flux-1-schnell-free`)
5. Saved to ecosystem settings

**Usage in Settings**:
```tsx
<CapabilityModelSelector
  capability="image_generation"
  value={ecosystemSettings.default_image_generation_model}
  onChange={(value) => handleModelChange('default_image_generation_model', value)}
/>
```

---

### 4. Model Resolution (Runtime)

**Service**: `UnifiedModelResolver` (`modules/providers/unified_model_resolver.py`)

**Resolution Flow**:
1. Create `ModelResolutionScope` with `capability="image_generation"`
2. Resolver checks:
   - Agent-specific model override
   - Ecosystem default model (from settings)
   - System default model
   - Provider default model
3. Returns `RuntimeCallSpec` with `litellm_model` (e.g., `openrouter/black-forest-labs/flux-1-schnell-free`)

**Example**:
```python
from modules.providers.unified_model_resolver import UnifiedModelResolver, ModelResolutionScope

resolver = UnifiedModelResolver()
scope = ModelResolutionScope(
    ecosystem_id=1,
    capability="image_generation"
)
call_spec = resolver.resolve_model(scope)
# call_spec.litellm_model = "openrouter/black-forest-labs/flux-1-schnell-free"
```

---

### 5. Image Generation Execution

#### **Via LiteLLM** (Direct API Call)
```python
import litellm

response = await litellm.aimage_generation(
    model="openrouter/black-forest-labs/flux-1-schnell-free",
    prompt="A futuristic cityscape at night",
    size="1024x1024",
    quality="standard",
    n=1
)

# Extract image data
image_url = response.data[0].url  # URL or base64
b64_json = response.data[0].b64_json  # Base64 encoded image
```

#### **Via Workflow Node** (`ImageGenerationNode`)
```yaml
nodes:
  - id: generate_1
    type: image_generation
    config:
      prompt: "{{ecosystem_description}} logo design"
      size: "1024x1024"
      quality: "standard"
      output_key: "image_url"
```

**Node Implementation** (`modules/workflows/nodes/ai_services.py`):
1. Resolves model using `UnifiedModelResolver`
2. Calls `litellm.aimage_generation()`
3. Extracts image data (URL or base64)
4. Uploads to ecosystem storage via `ImageUploadService`
5. Returns image URL in workflow state

---

## Supported Providers & Models

| Provider | Detection Method | Example Models | Notes |
|----------|-----------------|----------------|-------|
| **OpenRouter** | `output_modalities: ["image"]` | `black-forest-labs/flux-1-schnell-free`<br>`black-forest-labs/flux-1.1-pro`<br>`openai/dall-e-3` | ✅ Best option: free models available |
| **OpenAI** | Model name: `dall-e` | `dall-e-2`<br>`dall-e-3` | ✅ Direct OpenAI API |
| **Gemini** | Model name: `imagen` | `imagen-4.0-generate-001`<br>`gemini-2.0-flash-exp-image-generation` | ✅ Google's Imagen models |
| **Ollama** | N/A | None | ❌ No image generation support |

---

## Configuration

### Ecosystem-Level Configuration

**Location**: Settings → Model Configuration → Image Generation

**Steps**:
1. Select provider (e.g., OpenRouter)
2. Select model from dropdown (filtered to image generation models only)
3. Save

**Database**: `ecosystem_settings` table
```json
{
  "default_image_generation_model": "openrouter:black-forest-labs/flux-1-schnell-free"
}
```

### Agent-Level Override

Agents can override the ecosystem default:

**Database**: `agents` table, `model_config` column
```json
{
  "image_generation": {
    "provider": "openrouter",
    "model": "black-forest-labs/flux-1.1-pro"
  }
}
```

---

## Usage Examples

### Example 1: Workflow-Based Image Generation

**Use Case**: Auto-generate ecosystem branding (logo/cover photo)

**Workflow**: `generate-ecosystem-branding` (`imports/system/workflows.yaml`)

**Trigger**: API endpoint `/api/ecosystems/{id}/generate-branding`

**Flow**:
1. `ManualTriggerNode`: Receives request with `image_type` (logo or cover_photo)
2. `ImageGenerationNode`: Generates image using ecosystem's default model
3. `UpdateDatabaseFieldNode`: Updates `logo_url` or `cover_photo_url` in database
4. `LogNode`: Logs completion

**Frontend Integration**:
```tsx
<Button
  variant="outlined"
  startIcon={<AutoAwesomeIcon />}
  onClick={handleGenerateLogo}
  disabled={logoGenerating}
>
  AI Generate
</Button>
```

### Example 2: Agent Tool-Based Generation

**Tool**: `generate_image` (`modules/tools/image_generation_tool.py`)

**Usage**: Agents can call this tool during conversations

**Example Conversation**:
```
User: "Create a logo for my coffee shop"
Agent: [Calls generate_image tool]
Agent: "I've generated a logo for you: [image_url]"
```

---

## Troubleshooting

### Issue: No Models in Dropdown

**Symptoms**: Image generation capability dropdown is empty

**Causes**:
1. Provider not configured (missing API key)
2. Provider doesn't support image generation (e.g., Ollama)
3. Provider's `list_models()` not detecting image generation capability

**Solution**:
1. Check provider configuration in Settings → Providers
2. Use OpenRouter (has free image generation models)
3. Check provider logs for capability detection

### Issue: "Could not extract image data from provider response"

**Symptoms**: Workflow fails with empty `ImageResponse.data`

**Causes**:
1. Model mismatch (e.g., using OpenRouter model with Ollama provider)
2. Provider doesn't support the model
3. API key invalid or rate limited

**Solution**:
1. Ensure provider matches model (e.g., `openrouter:model` → OpenRouter provider)
2. Check API key validity
3. Review provider logs for API errors

### Issue: "No image generation model configured"

**Symptoms**: `UnifiedModelResolver` can't find a model

**Causes**:
1. No ecosystem default set
2. No system default configured
3. Provider not enabled

**Solution**:
1. Go to Settings → Model Configuration → Image Generation
2. Select provider and model
3. Save configuration

---

## API Reference

### LiteLLM Image Generation

```python
import litellm

# Async image generation
response = await litellm.aimage_generation(
    model="provider/model-name",  # e.g., "openrouter/black-forest-labs/flux-1-schnell-free"
    prompt="A description of the image",
    size="1024x1024",  # Optional: "512x512", "1024x1024", "1792x1024", etc.
    quality="standard",  # Optional: "standard" or "hd"
    style=None,  # Optional: "vivid" or "natural" (OpenAI only)
    n=1  # Number of images to generate
)

# Response structure
response.data[0].url  # Image URL (if available)
response.data[0].b64_json  # Base64 encoded image (if available)
```

### ImageGenerationNode Configuration

```yaml
nodes:
  - id: generate_image
    type: image_generation
    config:
      prompt: "{{dynamic_prompt}}"  # Supports Handlebars interpolation
      size: "1024x1024"
      quality: "standard"
      style: null
      output_key: "generated_image_url"  # Key to store result in workflow state
      entity_type: "ecosystem"  # Optional: for file association
      entity_id: "{{ecosystem_id}}"  # Optional
      image_type: "logo"  # Optional: metadata
```

---

## Future Enhancements

### Planned Features

1. **Image Editing**: Support for image-to-image models (DALL-E edit, Stable Diffusion inpainting)
2. **Style Presets**: Predefined style templates (logo, banner, avatar, etc.)
3. **Batch Generation**: Generate multiple variations in one request
4. **Image History**: Track all generated images per ecosystem
5. **Cost Tracking**: Monitor image generation costs per provider
6. **Advanced Parameters**: 
   - Negative prompts
   - Seed control for reproducibility
   - ControlNet/LoRA support
   - Aspect ratio presets

### Provider Expansion

- **Stability AI**: Direct Stable Diffusion API
- **Midjourney**: Via unofficial API
- **Replicate**: Access to community models
- **Hugging Face**: Inference API for open models

---

## Related Documentation

- **Workflow System**: `docs/features/LANGGRAPH_IMPLEMENTATION.md`
- **Provider System**: `docs/architecture/modules/providers/`
- **Model Resolution**: `modules/providers/unified_model_resolver.py`
- **Capability System**: `modules/providers/capability_system.py`
- **API Reference**: `docs/architecture/modules/api/settings.md`

---

## Changelog

### 2025-10-30
- ✅ Added `output_modalities` detection for OpenRouter
- ✅ Added Imagen detection for Gemini
- ✅ Implemented `ImageGenerationNode` for workflows
- ✅ Created `generate-ecosystem-branding` workflow
- ✅ Added UI integration (AI Generate buttons)
- ✅ Fixed model resolution for image generation capability
- 📝 Created this documentation

