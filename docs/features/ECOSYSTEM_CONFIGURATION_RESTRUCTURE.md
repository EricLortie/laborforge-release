# Ecosystem Configuration Restructure

## Overview

This document describes the restructuring of ecosystem configuration from a centralized system-level file to individual ecosystem-specific files. This change improves maintainability, organization, and scalability of the LaborForge ecosystem configuration system.

## Problem Statement

Previously, all ecosystem default model configurations were stored in a single file (`imports/system/ecosystem_defaults.yaml`), which created several issues:

1. **Poor Organization**: Ecosystem-specific configurations were mixed together in a system-level file
2. **Maintenance Complexity**: Changes to one ecosystem required editing a large, shared file
3. **Scalability Issues**: Adding new ecosystems required modifying the central file
4. **Inconsistent Structure**: Individual ecosystem folders existed but weren't used for configuration

## Solution

### New Structure

Ecosystem configurations are now stored in individual `ecosystem.yaml` files within each ecosystem's dedicated folder:

```
imports/
├── system/
│   └── provider_configs.yaml      # System-wide provider configurations only
└── ecosystems/
    ├── admin/
    │   └── ecosystem.yaml         # Complete admin ecosystem configuration
    ├── laborforge/
    │   └── ecosystem.yaml         # Complete laborforge ecosystem configuration
    └── sonder-uncertainly/
        └── ecosystem.yaml         # Complete sonder-uncertainly ecosystem configuration
```

### Configuration Format

Each `ecosystem.yaml` file now contains:

```yaml
# Basic ecosystem information
name: "Ecosystem Name"
slug: "ecosystem-slug"
description: "Ecosystem description"
system_prompt: |
  System prompt for the ecosystem
ecosystem_prompt: |
  Ecosystem-specific prompt
logo_url: ""
website_url: ""
contact_email: ""
is_active: true
primary_agent_name: "Agent Name"

# Default Models and Settings
default_llm_provider: "openai"
default_chat_model: "gpt-5-mini"
default_embedding_model: "huggingface:NV-Embed-v2"
default_reasoning_model: "gemini-2.5-pro"
default_chunk_size: 1000
default_chunk_overlap: 200
default_vector_collection: "default"

# Model configuration for UI Model Configuration tab
model_config:
  text_generation:
    provider: "openai"
    model: "gpt-5-mini"
  embedding:
    provider: "huggingface"
    model: "NV-Embed-v2"
  reasoning:
    provider: "gemini"
    model: "gemini-2.5-pro"
  image_generation:
    provider: "openai"
    model: "GPT-Image-1"
  image_analysis:
    provider: "openai"
    model: "gpt-5-mini"
  audio_generation:
    provider: "openrouter"
    model: "openrouter/audio-large-v1"
  audio_transcription:
    provider: "openai"
    model: "whisper-1"
  video_generation:
    provider: "openrouter"
    model: "openrouter/video-gen-v1"
  video_analysis:
    provider: "openai"
    model: "gpt-5-mini"

# Ecosystem-specific settings
settings:
  custom_setting: true
  local_dev:
    enabled: false
    provider: "ollama"
    endpoint: "http://localhost:11435"
```

## Implementation Changes

### 1. YAML Provider Importer Updates

The `modules/yaml_provider_importer.py` was updated to:

- Read from individual `ecosystem.yaml` files instead of the centralized system file
- Scan the `imports/ecosystems/` directory for ecosystem folders
- Process each ecosystem's configuration independently
- Maintain backward compatibility with existing database structure

### 2. Model Configuration

All ecosystems now use the latest model configurations:

- **Text Generation**: `openai:gpt-5-mini` (Latest fast general-purpose text generation)
- **Embedding**: `huggingface:NV-Embed-v2` (Top-ranked general embedding model)
- **Reasoning**: `gemini:gemini-2.5-pro` (Best Gemini model for complex reasoning)
- **Image Generation**: `openai:GPT-Image-1` (Latest image generation model)
- **Image Analysis**: `openai:gpt-5-mini` (Latest multimodal capable LLM)
- **Audio Generation**: `openrouter:openrouter/audio-large-v1` (Best available audio model)
- **Audio Transcription**: `openai:whisper-1` (Speech-to-text via OpenAI)
- **Video Generation**: `openrouter:openrouter/video-gen-v1` (Most capable video generation)
- **Video Analysis**: `openai:gpt-5-mini` (Latest multimodal reasoning model)

### 3. Ecosystem-Specific Settings

Each ecosystem maintains its own settings:

- **Admin Ecosystem**: `admin_only: true`, chunk size 1000, overlap 200
- **LaborForge**: `project_focused: true`, chunk size 2000, overlap 400
- **Sonder Uncertainly**: `experimental: true`, `uncertainty_focused: true`, chunk size 1500, overlap 300

## Benefits

### 1. Better Organization
- Each ecosystem has its own complete configuration file
- Clear separation between system-wide and ecosystem-specific settings
- Consistent with existing ecosystem folder structure

### 2. Improved Maintainability
- Changes to one ecosystem don't affect others
- Easier to understand and modify individual ecosystem configurations
- Reduced risk of configuration conflicts

### 3. Enhanced Scalability
- Adding new ecosystems requires only creating a new folder and `ecosystem.yaml` file
- No need to modify shared configuration files
- Supports independent ecosystem evolution

### 4. Single Source of Truth
- Each ecosystem has one comprehensive configuration file
- No need to cross-reference multiple files
- Clear hierarchy: system-wide configs in `/system/`, ecosystem-specific in `/ecosystems/`

## Migration Process

The migration was completed through the following steps:

1. **Updated ecosystem.yaml files** with new model configurations
2. **Modified YAML importer** to read from individual ecosystem files
3. **Tested new structure** with verification scripts
4. **Removed old system file** (`imports/system/ecosystem_defaults.yaml`)
5. **Updated documentation** to reflect new structure

## Verification

The new structure was verified using the existing model verification scripts:

```bash
docker exec laborforge-dev-api-1 python scripts/verify_models.py
```

All ecosystems now show the correct model configurations:
- ✅ Admin Ecosystem: Updated with new models
- ✅ LaborForge: Updated with new models  
- ✅ Sonder Uncertainly: Updated with new models

## Future Considerations

### Adding New Ecosystems

To add a new ecosystem:

1. Create a new folder in `imports/ecosystems/`
2. Add an `ecosystem.yaml` file with the complete configuration
3. Run the seeding process to import the new configuration

### Configuration Management

- Each ecosystem can be configured independently
- System-wide provider configurations remain in `imports/system/provider_configs.yaml`
- Ecosystem-specific settings are stored in individual `ecosystem.yaml` files

### Backward Compatibility

The new structure maintains backward compatibility with:
- Existing database schema
- API endpoints
- Frontend components
- Legacy configuration fields

## Conclusion

The ecosystem configuration restructure successfully addresses the original problems while maintaining system stability and improving long-term maintainability. The new structure provides a solid foundation for future ecosystem development and configuration management.




