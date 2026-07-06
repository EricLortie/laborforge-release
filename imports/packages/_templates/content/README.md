# Content Package Template

Content packages are self-contained document collections for RAG.

## What Are Content Packages?

Content packages:
- Create their own vector collection
- Can be installed into any ecosystem
- Are searchable via RAG
- May include an optional author agent persona
- Support newsletters, documentation, knowledge bases, and archives

## Content Types

| Type | Description | Use Case |
|------|-------------|----------|
| `newsletter` | Periodic publications | Email archives, blog posts |
| `documentation` | Technical documentation | Guides, references, manuals |
| `knowledge_base` | Curated knowledge | FAQs, wikis, help centers |
| `archive` | Historical records | Past projects, conversations |

## Quick Start

1. Copy this directory:
   ```bash
   cp -r imports/packages/_templates/content imports/packages/content/my-content
   ```

2. Rename template files:
   ```bash
   cd imports/packages/content/my-content
   mv manifest.json.template manifest.json
   mv documents/index.json.template documents/index.json
   mv documents/example-document.md.template documents/my-document.md
   ```

3. Replace placeholders in all files.

4. Add your actual documents to the `documents/` directory.

## Placeholders

| Placeholder | Description | Examples |
|-------------|-------------|----------|
| `{{PACKAGE_ID}}` | Unique package identifier | `weekly-insights` |
| `{{PACKAGE_NAME}}` | Display name | `Weekly Insights Newsletter` |
| `{{PACKAGE_DESCRIPTION}}` | Package description | |
| `{{AUTHOR}}` | Content author | `Jane Doe` |
| `{{AUTHOR_URL}}` | Author website | `https://example.com` |
| `{{LICENSE}}` | Content license | `CC-BY-4.0` |
| `{{CREATED_AT}}` | Creation date | `2026-02-09` |
| `{{CONTENT_TYPE}}` | Content type | `newsletter`, `documentation` |
| `{{COLLECTION_NAME}}` | Vector collection name | `weekly-insights` |
| `{{COLLECTION_DESCRIPTION}}` | Collection description | |
| `{{DEFAULT_CATEGORY}}` | Default document category | `articles` |
| `{{DOCUMENT_TITLE}}` | Document title | |
| `{{DOCUMENT_SUBTITLE}}` | Document subtitle | |
| `{{DOCUMENT_SUMMARY}}` | Brief summary | |
| `{{POST_DATE}}` | Publication date | `2026-02-09` |
| `{{TAG_1}}, {{TAG_2}}` | Document tags | |

## Directory Structure

```
my-content/
├── manifest.json           # Package manifest (required)
├── documents/
│   ├── index.json          # Document index with metadata (required)
│   ├── article-one.md      # Individual documents
│   ├── article-two.md
│   └── guides/             # Optional subdirectories by category
│       └── getting-started.md
├── agent/                  # Optional author agent
│   └── author.yaml
└── README.md               # Package documentation
```

## Document Index

The `documents/index.json` provides explicit metadata for each document:

```json
{
  "default_category": "articles",
  "default_rag_enabled": true,
  "collection_name": "my-newsletter",
  "documents": [
    {
      "filename": "issue-001.md",
      "title": "Issue #1: Welcome",
      "subtitle": "Introducing our newsletter",
      "category": "articles",
      "tags": ["introduction", "welcome"],
      "author": "Jane Doe",
      "post_date": "2026-01-15",
      "summary": "The inaugural issue of our newsletter",
      "featured": true,
      "sort_order": 1
    }
  ]
}
```

## Vector Collection Configuration

Content packages create their own vector collections:

| Field | Description | Default |
|-------|-------------|---------|
| `collection_name` | Vector collection name | `package_id` |
| `embedding_model` | Embedding model | System default |
| `chunk_size` | Document chunk size | System default |
| `chunk_overlap` | Overlap between chunks | System default |

## Optional Author Agent

Include an author agent persona that "wrote" the content:

```yaml
# agent/author.yaml
slug: "newsletter-author"
name: "Jane Doe"
tagline: "Newsletter curator and author"
description: |
  I'm the author of this newsletter series.
  I can discuss any of the topics covered.
persona:
  writing_style: "conversational, insightful"
  expertise: ["topic1", "topic2"]
```

Reference in manifest:
```json
{
  "author_agent": "agent/author.yaml"
}
```

## Example: Newsletter Archive

```
sonder-newsletter/
├── manifest.json
├── documents/
│   ├── index.json
│   ├── issue-001-welcome.md
│   ├── issue-002-deep-dive.md
│   └── issue-003-reflections.md
├── agent/
│   └── sonder.yaml
└── README.md
```

## RAG Integration

Once installed, documents are:
1. Chunked according to configuration
2. Embedded using the specified model
3. Stored in the vector collection
4. Searchable via `vector_search_documents` tool

Agents can search with:
```
vector_search_documents(query="topic", collection="my-newsletter")
```
