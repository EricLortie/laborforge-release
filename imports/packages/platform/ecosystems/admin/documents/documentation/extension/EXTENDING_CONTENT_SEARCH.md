# 7. Platform Content Search

**Audience:** Operator + contributor  
**Status:** Shipped reference (verify paths against IMPORT_PACKAGE_SYSTEM.md)  
**Part of:** [Platform Extension Guide](../PLATFORM_EXTENSION_GUIDE.md) hub  

## 7. Platform Content Search

Agents can search documentation from platform ecosystems, not just their own ecosystem.

### How It Works

1. **Ecosystem Flag**: Ecosystems with `content_publicly_searchable: true` in settings make their content searchable platform-wide

2. **RAG Search Tool**: `rag_search_content` includes platform content by default
   - `include_system_content: bool = True` (default)
   - When true, searches ecosystems marked as publicly searchable
   - Results include `source_ecosystem_id` in citations

3. **Platform Ecosystems**: By default, these ecosystems have publicly searchable content:
   - **Admin** (admin): Platform documentation, architecture guides, extension patterns
   - **Brand** (laborforge): Product information, marketing content
   - **Social** (the-lofts): Community knowledge, social guidelines

### Marking an Ecosystem's Content as Searchable

Add to `ecosystem.yaml`:

```yaml
settings:
  # Allow agents in other ecosystems to search this ecosystem's content
  content_publicly_searchable: true
```

### Agent Usage

Agents automatically get platform documentation in RAG searches:

```python
# Default behavior - includes system content
results = await rag_search_content(
    query="how do I add a new provider?"
)

# Explicit - only search own ecosystem
results = await rag_search_content(
    query="how do I add a new provider?",
    include_system_content=False
)
```

### What Gets Indexed

Content from platform ecosystems is searchable when:
1. The ecosystem has `content_publicly_searchable: true`
2. Documents are uploaded and vectorized in that ecosystem
3. For admin ecosystem: everything in `imports/packages/platform/ecosystems/admin/documents/`

### Result Attribution

Results include source information:
```json
{
  "citation": {
    "document_title": "PLATFORM_EXTENSION_GUIDE.md",
    "source_ecosystem_id": 1,
    "collection_name": "admin_documentation"
  }
}
```

---
