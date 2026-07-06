# System Import Files

This directory contains CSV files for seeding system-wide configurations during app initialization.

## Files

### `provider_defaults.csv`
System-wide provider configurations including:
- `provider_name`: The provider identifier (e.g., "openai", "gemini", "huggingface")
- `client_class`: Python class path for the provider client
- `default_chat_model`: Default chat/completion model for the provider
- `default_embedding_model`: Default embedding model for the provider
- `default_reasoning_model`: Default reasoning model for the provider
- `api_key_env`: Environment variable name for the API key
- `config_data`: JSON string with additional provider-specific configuration
- `is_enabled`: Whether the provider is enabled by default
- `priority`: Provider priority for fallback scenarios

### `model_capabilities.csv`
Model capability definitions including:
- `model_name`: Full model identifier (e.g., "gpt-4o", "BAAI/bge-large-en-v1.5")
- `provider`: Provider name for the model
- `capabilities`: JSON array of model capabilities (e.g., ["text_generation", "embed"])
- `input_types`: JSON array of supported input types
- `output_types`: JSON array of supported output types
- `context_length`: Maximum context length in tokens
- `model_size`: Model size (e.g., "7B", "175B")
- `quantization`: Quantization level if applicable
- `description`: Human-readable model description
- `pricing`: JSON object with pricing information
- `is_available`: Whether the model is currently available

### `ecosystem_default_models.csv`
Ecosystem-specific default model configurations including:
- `ecosystem_slug`: Ecosystem identifier (e.g., "admin", "laborforge")
- `default_llm_provider`: Default LLM provider for the ecosystem
- `default_chat_model`: Default chat model for the ecosystem
- `default_embedding_model`: Default embedding model for the ecosystem
- `default_reasoning_model`: Default reasoning model for the ecosystem
- `default_chunk_size`: Default chunk size for document processing
- `default_chunk_overlap`: Default chunk overlap for document processing
- `default_vector_collection`: Default vector collection name
- `settings`: JSON string with additional ecosystem-specific settings

## Usage

These files are automatically imported during database seeding via the `ProviderModelImporter` class. The importer:

1. Reads CSV files from the `imports/system/` directory
2. Creates or updates database records for providers, models, and ecosystem defaults
3. Ensures all configurations are properly stored in the database
4. Provides a clean, maintainable way to configure the system

## Benefits

- **No Hardcoded Values**: All provider and model configurations come from CSV files
- **Easy Maintenance**: Update configurations by editing CSV files
- **Version Control**: Configuration changes can be tracked in git
- **Environment Specific**: Different environments can use different CSV files
- **Scalable**: Easy to add new providers and models without code changes

## Adding New Providers

1. Add a new row to `provider_defaults.csv`
2. Add corresponding model rows to `model_capabilities.csv`
3. Update ecosystem defaults in `ecosystem_default_models.csv` if needed
4. Re-run seeding to apply changes

## Adding New Models

1. Add a new row to `model_capabilities.csv`
2. Ensure the provider exists in `provider_defaults.csv`
3. Update ecosystem defaults if the model should be a default
4. Re-run seeding to apply changes

## Seeding Process

The seeding process follows this order:
1. Import provider defaults
2. Import model capabilities  
3. Import ecosystem default models
4. Apply system-wide settings

This ensures that all dependencies are properly established before use. 