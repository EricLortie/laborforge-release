# Researcher Agent Package

Multi-source research analyst that combines web intelligence, internal knowledge bases, and structured data to produce comprehensive, citation-backed research outputs.

## Overview

The Researcher agent is the platform's investigative and analytical engine. It operates across:
- **External sources**: Web search, current events, authoritative references
- **Internal knowledge**: Platform knowledge bases, documentation, ecosystem content
- **Knowledge graph**: Entity verification, relationship mapping

## Capabilities

| Capability | Description |
|------------|-------------|
| `research` | Primary research and investigation |
| `web_search` | External web search integration |
| `knowledge_synthesis` | Combining multiple sources |
| `fact_checking` | Verification and cross-referencing |
| `entity_verification` | Knowledge graph validation |
| `document_analysis` | Document parsing and extraction |

## Required MCP Servers

This agent requires the following MCP servers to function:
- `search` - Web search tools
- `content` - RAG and document access
- `memory` - Agent memory operations
- `ontology` - Knowledge graph operations
- `workflow` - Workflow triggering

## Installation

```bash
# Via CLI
laborforge agent install researcher --ecosystem admin

# Or during seeding
# Add to ecosystem's agents/index.json
```

## Usage

The Researcher excels at:
- Multi-source investigations
- Fact-checking and verification
- Knowledge synthesis and reporting
- Citation-backed research outputs

### Example Prompts

- "Research the latest developments in AI agent architectures"
- "Find information about X and cross-reference with our internal documentation"
- "Verify the claims in this document against authoritative sources"
- "Synthesize information about topic Y from all available sources"

## Configuration

### Model Compatibility

Works with any capable LLM. Researcher inherits the ecosystem default (Tier 1
working). Platform launch tiers — see `docs/architecture/LAUNCH_MODELS.md`:
- Tier 1 (default): `deepseek/deepseek-v4-pro` — $0.435/$0.870 per M, 1M ctx
- Fallback: `google/gemini-3.1-flash-lite` — $0.25/$1.50 per M, 1M ctx, vision
- Last-resort: `moonshotai/kimi-k2.6` — $0.73/$3.49 per M, 262k ctx

### Access Policy

- **Listed**: Yes
- **Access Level**: Public
- **Chat Policy**: Authenticated users

## License

MIT License - See LICENSE file in repository root.
