# Package Template

This template provides the structure for creating a new LaborForge import package.

## Quick Start

1. Copy this entire `_template` directory to a new directory with your package ID:
   ```bash
   cp -r imports/packages/_template imports/packages/my-package
   ```

2. Rename `.template` files by removing the `.template` extension:
   ```bash
   cd imports/packages/my-package
   mv manifest.json.template manifest.json
   mv ecosystems/example ecosystems/my-ecosystem
   # etc.
   ```

3. Edit the files and replace the `{{PLACEHOLDER}}` values with your content.

4. Or use the CLI tool:
   ```bash
   python scripts/create_package.py \
     --id my-package \
     --name "My Package" \
     --ecosystems my-ecosystem
   ```

## Package Structure

```
my-package/
├── manifest.json              # Package metadata (required)
├── system/                    # System configs (optional)
│   └── *.yaml                 # Workflows, providers, etc.
└── ecosystems/
    └── my-ecosystem/
        ├── ecosystem.yaml     # Ecosystem configuration
        ├── api_keys.yaml      # Ecosystem-specific API keys (optional, gitignored)
        ├── agents/
        │   ├── index.json     # Agent manifest
        │   └── *.yaml         # Individual agent configs
        ├── documents/
        │   ├── index.json     # Document manifest with metadata
        │   └── {category}/    # Document files by category
        │       └── *.md
        ├── jobs.yaml          # Job definitions (optional)
        └── users.yaml         # User definitions (optional)
```

## Placeholders

Replace these placeholders in the template files:

| Placeholder | Description |
|-------------|-------------|
| `{{PACKAGE_ID}}` | Unique package identifier (e.g., `my-newsletter`) |
| `{{PACKAGE_NAME}}` | Display name (e.g., `My Newsletter Archive`) |
| `{{PACKAGE_DESCRIPTION}}` | Package description |
| `{{AUTHOR}}` | Package author |
| `{{LICENSE}}` | License (e.g., `MIT`, `CC-BY-4.0`) |
| `{{CREATED_AT}}` | Creation date (YYYY-MM-DD) |
| `{{ECOSYSTEM_SLUG}}` | Ecosystem slug (e.g., `my-ecosystem`) |
| `{{ECOSYSTEM_NAME}}` | Ecosystem display name |
| `{{ECOSYSTEM_DESCRIPTION}}` | Ecosystem description |
| `{{PRIMARY_AGENT_NAME}}` | Primary agent name |
| `{{PRIMARY_AGENT_SLUG}}` | Primary agent slug |
| `{{AGENT_PERSONA}}` | Agent's personality description |
| `{{AGENT_ROLE}}` | Agent's role and responsibilities |
| `{{AGENT_EMAIL}}` | Agent's contact email |

## Dependencies

If your package requires the platform package (recommended):
```json
{
  "requires": ["platform"]
}
```

This ensures admin, laborforge, and the-lofts ecosystems are available.

## Document Index

The `documents/index.json` file provides explicit metadata for each document:

```json
{
  "default_category": "documentation",
  "default_rag_enabled": true,
  "documents": [
    {
      "filename": "MY_DOC.md",
      "title": "My Document Title",
      "subtitle": "Optional subtitle",
      "category": "documentation",
      "tags": ["tag1", "tag2"],
      "author": "Optional Author",
      "post_date": "2026-01-15",
      "featured": false
    }
  ]
}
```

## API Keys (Per-Ecosystem)

Ecosystems can have their own API keys for LLM and other providers. This is useful when:
- The ecosystem is NOT a platform ecosystem (`is_platform: false`)
- The ecosystem needs different keys than the admin provides

**Setup:**
1. Copy the template:
   ```bash
   cp ecosystems/example/api_keys.yaml.template ecosystems/my-ecosystem/api_keys.yaml
   ```

2. Add your keys (flat format):
   ```yaml
   openrouter_api_key: "sk-or-..."
   tavily_api_key: "tvly-..."
   ```

3. The file is automatically gitignored - never commit actual keys.

**Inheritance:**
- Platform ecosystems (`is_platform: true`) cascade credentials from admin
- Non-platform ecosystems must provide their own keys or use replication policy

See `ecosystems/example/api_keys.yaml.template` for full documentation.

## Best Practices

1. **Use meaningful slugs**: Slugs are used for URLs and references
2. **Provide document metadata**: Explicit titles are better than inferred ones
3. **Declare dependencies**: If your package needs platform features, require `platform`
4. **Version your package**: Use semantic versioning (e.g., `1.0.0`)
5. **Tag your content**: Tags help with discovery and organization
6. **Never commit API keys**: Use `api_keys.yaml` (gitignored) not `api_keys.yaml.template`
