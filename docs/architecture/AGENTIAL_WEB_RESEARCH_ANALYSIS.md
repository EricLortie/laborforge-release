# Agential Web Research for Pricing Data

**Date**: 2025-10-12  
**Purpose**: Analyze current web scraping vs. agent-based research for pricing updates  
**Question**: Should we replace brittle HTML scraping with agent-powered workflows?  
**Answer**: **YES - with specific MCP servers and workflow design**

---

## Part 1: Current State Analysis

### **Current Approach: Brittle HTML Scraping** 🔴

**Location**: `modules/pricing_scraper.py`

```python
# Current approach (FRAGILE)
def _extract_gemini_pricing(self, html_content: str) -> Dict:
    # Regex HTML parsing
    table_pattern = r'<table[^>]*>.*?</table>'
    tables = re.findall(table_pattern, html_content, re.DOTALL)
    
    model_pattern = r'Gemini\s+[\d\.]+\s+(Pro|Flash|Flash-Lite)'
    models = re.findall(model_pattern, table, re.IGNORECASE)
    
    pricing_pattern = r'\$[\d,]+\.?\d*'
    prices = re.findall(pricing_pattern, table_html)
    
    # Hope this works
    input_price = numeric_prices[0] if numeric_prices else 0.0
    output_price = numeric_prices[1] if len(numeric_prices) > 1 else 0.0
```

**Problems**:
- ❌ Breaks when Google changes HTML structure
- ❌ Can't handle dynamic content (JavaScript)
- ❌ No semantic understanding of pricing context
- ❌ Assumes price order (input, then output)
- ❌ No validation of extracted data
- ❌ No fallback when regex fails
- ❌ Single-purpose (Gemini only, would need new regex for each provider)

**Grade**: **F - Completely inadequate for production**

---

### **Intended Approach: Agent-Based Research** ✅

**What Admin Agent SHOULD Do**:

```
User/Scheduled Task: "Research and update pricing for OpenAI models"
     ↓
Admin Agent receives task
     ↓
Agent uses tools:
  1. tavily_search_tool("OpenAI GPT-4 pricing per token 2025")
  2. browser_tool("https://openai.com/pricing")
  3. Jina Reader ("https://openai.com/pricing") → LLM-friendly markdown
  4. Extract structured data from results
  5. Validate pricing makes sense (sanity checks)
  6. sync_models_from_provider("openai") → updates database
  7. save_agent_memory (category='pricing_research') → audit trail
     ↓
Database updated with verified pricing
     ↓
Admin Agent reports: "Updated pricing for 12 OpenAI models. GPT-4 pricing changed from $X to $Y (source: openai.com/pricing, verified: 2025-10-12)"
```

**Grade**: **A - This is the gold standard**

---

## Part 2: Current Tools Available

### **2.1 Tavily Search** (Already Integrated) ✅

**Type**: Paid API search service  
**Integration**: `tools/tavily_search.py`  
**Used By**: Admin Agent (`tavily_search_tool`)

**Capabilities**:
- ✅ Real-time web search
- ✅ Returns clean, structured results
- ✅ Answer extraction (brief summary)
- ✅ Source URLs with snippets
- ✅ Fast (API-based)

**Limitations**:
- ⚠️ Paid service ($X per 1000 searches)
- ⚠️ Rate limits (10/min by default)
- ⚠️ No deep page scraping (just search results)
- ⚠️ Doesn't extract full page content

**When to Use**:
- Finding pricing pages
- Getting latest news about pricing changes
- Quick fact-checking
- Discovery of new resources

**Example**:
```python
result = tavily_search_tool("OpenAI GPT-4o pricing per million tokens 2025")
# Returns: Top 5 results with snippets, likely including openai.com/pricing
```

**Status**: ✅ **KEEP** - Excellent for discovery phase

---

### **2.2 Browser Tool** (Already Integrated) ✅

**Type**: Basic HTTP fetcher  
**Integration**: `tools/browser_tool.py` (assumed)  
**Used By**: Admin Agent (`browser_tool`)

**Capabilities**:
- ✅ Fetches full page HTML
- ✅ Basic text extraction
- ✅ No JavaScript execution needed

**Limitations**:
- ❌ Returns raw HTML (not LLM-friendly)
- ❌ No JavaScript support (many modern sites need it)
- ❌ No markdown conversion
- ❌ Limited to static pages

**When to Use**:
- Simple static pages
- Documentation sites
- API reference pages

**Status**: ⚠️ **UPGRADE NEEDED** - Works but not optimal

---

### **2.3 Wikipedia Tool** (Already Integrated) ✅

**Type**: Wikipedia API wrapper  
**Integration**: `tools/wikipedia_tool.py` (assumed)  
**Used By**: Admin Agent (`wikipedia_tool`)

**Capabilities**:
- ✅ Structured Wikipedia content
- ✅ Clean text extraction
- ✅ Good for general knowledge

**Limitations**:
- ❌ Not useful for pricing data
- ❌ No real-time information
- ❌ No company-specific details

**When to Use**:
- General model architecture research
- Company background
- Technology explanations

**Status**: ✅ **KEEP** - Useful for context but not pricing

---

## Part 3: Recommended Additions

### **3.1 Jina AI Reader** 🌟 TOP RECOMMENDATION

**Type**: Free/paid API for LLM-friendly web extraction  
**URL**: https://jina.ai/reader  
**API**: `https://r.jina.ai/{url}`

**Why It's Perfect**:
- ✅ Converts any webpage to clean markdown
- ✅ LLM-friendly format (no HTML noise)
- ✅ Handles JavaScript-rendered content
- ✅ Free tier available (1M requests/month)
- ✅ Simple integration (just HTTP GET)
- ✅ Works with ANY URL

**Example**:
```python
# Simple HTTP GET
import requests

url = "https://openai.com/pricing"
markdown = requests.get(f"https://r.jina.ai/{url}").text

# Now Agent can parse markdown easily:
# "## GPT-4
#  **Input**: $0.03 per 1K tokens
#  **Output**: $0.06 per 1K tokens"
```

**Integration as MCP Tool**:
```python
# modules/tools/jina_reader_tool.py

@tool
def jina_reader(url: str, options: dict = None) -> str:
    """
    Convert any webpage to LLM-friendly markdown using Jina AI Reader.
    
    Perfect for extracting pricing information from provider websites.
    
    Args:
        url: Full URL to convert to markdown
        options: Optional settings (timeout, etc.)
    
    Returns:
        Clean markdown representation of the page
    
    Example:
        markdown = jina_reader("https://openai.com/pricing")
        # Returns: Clean markdown with pricing tables
    """
    try:
        jina_url = f"https://r.jina.ai/{url}"
        response = requests.get(jina_url, timeout=30)
        response.raise_for_status()
        return response.text
    except Exception as e:
        return f"Error reading URL: {str(e)}"
```

**Cost**: FREE for 1M requests/month, then $0.02 per 1000 requests

**Status**: 🌟 **HIGHLY RECOMMEND** - Easy win, perfect for pricing pages

---

### **3.2 Firecrawl MCP Server** 🔥 BEST FOR DEEP SCRAPING

**Type**: Open-source MCP server for web scraping  
**GitHub**: https://github.com/mendableai/firecrawl-mcp-server  
**Firecrawl API**: https://firecrawl.dev

**Why It's Excellent**:
- ✅ Full MCP protocol support (auto-discoverable tools)
- ✅ Handles JavaScript-rendered pages
- ✅ Supports crawling multiple pages
- ✅ Markdown output (LLM-friendly)
- ✅ Screenshot capability
- ✅ Sitemap parsing
- ✅ Rate limit handling built-in

**Tools Provided**:
1. `firecrawl_scrape` - Scrape single URL to markdown
2. `firecrawl_crawl` - Crawl entire site/section
3. `firecrawl_map` - Get site structure/sitemap

**Integration**:
```yaml
# imports/mcp_servers/platform/firecrawl.yaml

name: firecrawl
display_name: "Firecrawl Web Scraping"
description: "Deep web scraping with JavaScript support and markdown output"
transport_type: "stdio"
scope: "platform"  # Available to all ecosystems
is_official: false
is_internal: false

required_secrets:
  - FIRECRAWL_API_KEY

mcp_connection:
  command: "npx"
  args: ["-y", "@mendable/firecrawl-mcp-server"]
  env_mapping:
    FIRECRAWL_API_KEY: "api_key"

mcp_tools:
  - name: "firecrawl_scrape"
    description: "Scrape a single URL and convert to markdown"
    required_params: ["url"]
    optional_params: ["formats", "onlyMainContent", "includeTags", "excludeTags"]
    returns: {"markdown": "string", "html": "string", "metadata": "object"}
  
  - name: "firecrawl_crawl"
    description: "Crawl multiple pages from a website"
    required_params: ["url"]
    optional_params: ["limit", "maxDepth", "allowBackwardLinks"]
    returns: {"pages": "array"}
  
  - name: "firecrawl_map"
    description: "Get site structure and all available URLs"
    required_params: ["url"]
    returns: {"urls": "array"}
```

**Usage by Admin Agent**:
```python
# Agent workflow
result = firecrawl_scrape(
    url="https://openai.com/pricing",
    formats=["markdown"],
    onlyMainContent=True
)

# Returns clean markdown of pricing page
# Agent can now parse pricing tables easily
```

**Cost**: 
- **Free tier**: 500 requests/month
- **Paid**: $20/month for 10,000 requests

**Status**: 🔥 **RECOMMEND** - Best for complex pages with JS

---

### **3.3 Apify MCP Server** 🕷️ ENTERPRISE OPTION

**Type**: Enterprise web scraping platform with MCP server  
**GitHub**: https://github.com/apify/apify-mcp-server  
**Apify Platform**: https://apify.com

**Why It's Powerful**:
- ✅ 1,500+ pre-built scrapers ("actors")
- ✅ Handles any website complexity
- ✅ Browser automation (Playwright/Puppeteer)
- ✅ Proxy rotation built-in
- ✅ Scheduled runs
- ✅ Cloud-based (no local resources)
- ✅ Dataset storage and export

**Tools Provided**:
1. `apify_run_actor` - Run pre-built or custom scraper
2. `apify_get_dataset` - Retrieve scraped data
3. `apify_search_actors` - Find relevant scrapers

**Example Use Case**:
```python
# Use pre-built Google Search scraper
result = apify_run_actor(
    actor_id="apify/google-search-scraper",
    input={
        "queries": ["OpenAI GPT-4 pricing"],
        "maxPagesPerQuery": 5
    }
)

# Use pre-built website scraper
result = apify_run_actor(
    actor_id="apify/website-content-crawler",
    input={
        "startUrls": [{"url": "https://openai.com/pricing"}],
        "maxCrawlPages": 10
    }
)
```

**Cost**:
- **Free tier**: 5,000 platform credits/month (~500 scraping runs)
- **Paid**: $49/month for 150,000 credits

**Status**: 🕷️ **OPTIONAL** - Overkill for pricing, but excellent for complex scraping

---

### **3.4 SearXNG** (Open Source Search Alternative) 🔓

**Type**: Open-source metasearch engine  
**GitHub**: https://github.com/searxng/searxng  
**Self-Hosted**: Yes (Docker)

**Why Consider It**:
- ✅ 100% open source and self-hosted
- ✅ NO API costs
- ✅ Aggregates results from multiple search engines
- ✅ Privacy-focused (no tracking)
- ✅ JSON API available

**Limitations**:
- ❌ Requires self-hosting (infrastructure cost)
- ❌ Results may be less refined than Tavily
- ❌ No built-in answer extraction
- ❌ Maintenance overhead

**Integration**:
```python
# modules/tools/searxng_tool.py

@tool
def searxng_search(query: str, categories: list = None) -> str:
    """
    Search using self-hosted SearXNG instance.
    
    Free alternative to Tavily for web search.
    """
    searxng_url = os.getenv("SEARXNG_URL", "http://localhost:8080")
    
    params = {
        "q": query,
        "format": "json",
        "categories": categories or ["general"]
    }
    
    response = requests.get(f"{searxng_url}/search", params=params)
    results = response.json()
    
    # Format results similar to Tavily
    return _format_searxng_results(results)
```

**Docker Setup**:
```yaml
# docker-compose.dev.yml

services:
  searxng:
    image: searxng/searxng:latest
    ports:
      - "8080:8080"
    volumes:
      - ./config/searxng:/etc/searxng
    environment:
      - SEARXNG_SETTINGS_PATH=/etc/searxng/settings.yml
    profiles: ["optional"]  # Like MinIO
```

**Cost**: 
- **Hosting**: ~$5-10/month for small VPS
- **API calls**: UNLIMITED

**Status**: 🔓 **OPTIONAL** - Good for cost savings, but maintenance overhead

---

### **3.5 Jina Search API** 🔍 ALTERNATIVE TO TAVILY

**Type**: AI-native search API  
**URL**: https://jina.ai/search  
**API**: `https://s.jina.ai/{query}`

**Why It's Good**:
- ✅ Similar to Tavily (AI-optimized results)
- ✅ Returns structured, LLM-friendly responses
- ✅ Grounding sources (citations)
- ✅ Fast and reliable

**Integration**:
```python
# modules/tools/jina_search_tool.py

@tool
def jina_search(query: str) -> str:
    """
    Search using Jina AI Search API.
    
    Alternative to Tavily with similar capabilities.
    """
    api_key = os.getenv("JINA_API_KEY")
    
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Accept": "application/json"
    }
    
    response = requests.get(
        f"https://s.jina.ai/{query}",
        headers=headers
    )
    
    return response.json()
```

**Cost**:
- **Free tier**: 1M requests/month (search)
- **Paid**: $20/month for 10M requests

**Status**: 🔍 **ALTERNATIVE** - Good backup to Tavily

---

## Part 4: Recommended Architecture

### **Gold Standard: Agential Pricing Research Workflow**

```
┌─────────────────────────────────────────────────────────────┐
│        Scheduled Task (Daily 2am)                            │
│    "Admin Agent, update pricing for all providers"          │
└────────────────────┬─────────────────────────────────────────┘
                     ↓
┌─────────────────────────────────────────────────────────────┐
│               Admin Agent                                    │
│    Tools Available:                                          │
│    1. tavily_search_tool (discovery)                         │
│    2. jina_reader (extract pricing pages)                    │
│    3. firecrawl_scrape (complex pages with JS)               │
│    4. sync_models_from_provider (update database)            │
│    5. save_agent_memory (audit trail)                        │
└────────────────────┬─────────────────────────────────────────┘
                     ↓
┌─────────────────────────────────────────────────────────────┐
│            Step 1: Discovery                                 │
│    Agent: "I need to find OpenAI pricing page"              │
│    Tool: tavily_search("OpenAI GPT-4 pricing 2025")         │
│    Result: Top URLs including openai.com/pricing             │
└────────────────────┬─────────────────────────────────────────┘
                     ↓
┌─────────────────────────────────────────────────────────────┐
│         Step 2: Extract Content                              │
│    Agent: "Let me extract the pricing page"                 │
│    Tool: jina_reader("https://openai.com/pricing")          │
│    Result: Clean markdown with pricing tables                │
│                                                              │
│    Markdown Output:                                          │
│    ## GPT-4                                                  │
│    | Model | Input (per 1M) | Output (per 1M) |           │
│    |-------|-----------------|------------------|           │
│    | gpt-4 | $30.00 | $60.00 |                            │
│    | gpt-4-turbo | $10.00 | $30.00 |                       │
└────────────────────┬─────────────────────────────────────────┘
                     ↓
┌─────────────────────────────────────────────────────────────┐
│         Step 3: Parse & Validate                             │
│    Agent: "I found these prices, let me validate"           │
│    Agent (internal reasoning):                               │
│    - gpt-4: input $30/1M, output $60/1M ✅                  │
│    - gpt-4-turbo: input $10/1M, output $30/1M ✅            │
│    - Sanity check: output > input ✅                         │
│    - Sanity check: prices reasonable ✅                      │
└────────────────────┬─────────────────────────────────────────┘
                     ↓
┌─────────────────────────────────────────────────────────────┐
│          Step 4: Update Database                             │
│    Tool: update_model_capabilities(                          │
│        provider="openai",                                    │
│        model_name="gpt-4",                                   │
│        input_price_per_1m=30.00,                             │
│        output_price_per_1m=60.00,                            │
│        verification_url="https://openai.com/pricing",        │
│        verified_by="admin-agent",                            │
│        data_source="agent_research"                          │
│    )                                                         │
└────────────────────┬─────────────────────────────────────────┘
                     ↓
┌─────────────────────────────────────────────────────────────┐
│         Step 5: Audit Trail                                  │
│    Tool: save_agent_memory(                                  │
│        category="pricing_research",                          │
│        content="Updated OpenAI pricing on 2025-10-12. "     │
│                "gpt-4 pricing unchanged at $30/$60 per 1M. " │
│                "Source: openai.com/pricing",                 │
│        importance=0.8                                        │
│    )                                                         │
└────────────────────┬─────────────────────────────────────────┘
                     ↓
┌─────────────────────────────────────────────────────────────┐
│              Final Report                                    │
│    Agent: "Pricing update complete. Updated 12 OpenAI       │
│            models. No pricing changes detected. Next check:  │
│            2025-10-13 at 2am."                               │
└──────────────────────────────────────────────────────────────┘
```

**Why This Works**:
- ✅ Agent has semantic understanding (not regex)
- ✅ Can handle any page structure changes
- ✅ Validates data before updating
- ✅ Full audit trail with reasoning
- ✅ Can adapt to new providers easily
- ✅ Handles errors gracefully (fallback to alternative tools)

---

## Part 5: Implementation Roadmap

### **Phase 1: Add Jina Reader** (1-2 hours) 🌟 QUICK WIN

**Files to Create**:
```
+ modules/tools/jina_reader_tool.py
+ imports/system/tools/jina_reader.yaml
```

**Implementation**:
```python
# modules/tools/jina_reader_tool.py

from langchain.tools import tool
import requests
import logging

logger = logging.getLogger(__name__)

@tool
def jina_reader(url: str) -> str:
    """
    Convert any webpage to clean, LLM-friendly markdown.
    
    Perfect for extracting pricing information, documentation,
    or any web content in a format that's easy to parse.
    
    Args:
        url: Full URL to convert (must include http:// or https://)
    
    Returns:
        Clean markdown representation of the page
    
    Example:
        markdown = jina_reader("https://openai.com/pricing")
        # Agent can now easily parse pricing tables
    """
    try:
        jina_url = f"https://r.jina.ai/{url}"
        
        logger.info(f"Fetching markdown for: {url}")
        
        response = requests.get(jina_url, timeout=30)
        response.raise_for_status()
        
        markdown = response.text
        
        logger.info(f"Successfully extracted {len(markdown)} chars of markdown")
        
        return markdown
        
    except requests.exceptions.Timeout:
        return f"Error: Request timed out after 30 seconds for {url}"
    except requests.exceptions.HTTPError as e:
        return f"Error: HTTP {e.response.status_code} for {url}"
    except Exception as e:
        logger.error(f"Error in jina_reader for {url}: {e}")
        return f"Error extracting content: {str(e)}"
```

```yaml
# imports/system/tools/jina_reader.yaml

- tool_name: "jina_reader"
  display_name: "Jina Reader (Web to Markdown)"
  description: "Convert any webpage to clean, LLM-friendly markdown. Perfect for extracting pricing, documentation, or structured content."
  requires_api_key: false  # Free tier doesn't require API key
  
  implementation:
    module_path: "modules.tools.jina_reader_tool"
    function_name: "jina_reader"
  
  capabilities:
    freshness_enabled: true
    parallel_safe: true
    requires_api_key: false
    supports_streaming: false
    max_input_length: 2048  # Max URL length
    rate_limit_per_minute: 60  # Free tier
  
  default_when_to_use_prompt: |
    Use this tool when you need to extract clean, structured content from a webpage.
    Especially useful for:
    - Pricing pages
    - API documentation
    - Blog posts or articles
    - Any page where you need to parse tables or structured data
    
    This tool converts HTML to markdown, making it much easier to extract specific information.
  
  default_how_to_use_prompt: |
    Provide the full URL (including https://) of the page you want to convert.
    The tool will return clean markdown that's easy to parse.
    
    Example: jina_reader("https://openai.com/pricing")
  
  config_data:
    timeout: 30
    max_content_length: 1000000  # 1MB
  
  usage_limits:
    requests_per_minute: 60
    requests_per_hour: 1000
    daily_limit: 20000  # Well within 1M/month free tier
```

**Testing**:
```python
# Quick test
from modules.tools.jina_reader_tool import jina_reader

markdown = jina_reader("https://openai.com/pricing")
print(markdown)
# Should show clean markdown with pricing tables
```

**Time**: 1-2 hours  
**Impact**: 🌟 **MASSIVE** - Enables agent-based pricing research immediately  
**Cost**: FREE (1M requests/month)

---

### **Phase 2: Add Firecrawl MCP Server** (2-3 hours) 🔥

**Files to Create**:
```
+ imports/mcp_servers/platform/firecrawl.yaml
+ modules/seed_mcp_definitions.py (update)
```

**Implementation**:
```yaml
# imports/mcp_servers/platform/firecrawl.yaml

mcp_servers:
  firecrawl:
    display_name: "Firecrawl Web Scraping"
    description: "Advanced web scraping with JavaScript support, perfect for complex pricing pages"
    docker_image: null  # External server
    transport_type: "stdio"
    scope: "platform"
    is_official: false
    is_internal: false
    
    required_secrets:
      - FIRECRAWL_API_KEY
    
    config_schema:
      type: "object"
      properties:
        api_key:
          type: "string"
          description: "Firecrawl API key"
      required: ["api_key"]
    
    default_permissions:
      permission_level: "read"
      rate_limit_per_minute: 10
    
    mcp_connection:
      command: "npx"
      args: ["-y", "@mendable/firecrawl-mcp-server"]
      env_mapping:
        FIRECRAWL_API_KEY: "api_key"
    
    mcp_tools:
      - name: "firecrawl_scrape"
        description: "Scrape a single URL and convert to markdown, handling JavaScript-rendered content"
        required_params: ["url"]
        optional_params: ["formats", "onlyMainContent", "includeTags", "excludeTags"]
        returns: {"markdown": "string", "html": "string", "metadata": "object"}
      
      - name: "firecrawl_crawl"
        description: "Crawl multiple pages from a website following links"
        required_params: ["url"]
        optional_params: ["limit", "maxDepth", "allowBackwardLinks"]
        returns: {"pages": "array"}
      
      - name: "firecrawl_map"
        description: "Get complete site structure and all available URLs"
        required_params: ["url"]
        returns: {"urls": "array"}
```

**Enable for Admin Agent**:
```python
# In database or via API
POST /api/mcp-servers/instances
{
  "definition_name": "firecrawl",
  "ecosystem_id": 1,  # Admin ecosystem
  "connection_config": {
    "api_key": "${FIRECRAWL_API_KEY}"
  },
  "enabled": true
}

# Associate with Admin Agent
POST /api/mcp-servers/instances/{instance_id}/agents
{
  "agent_id": 1,  # Admin Agent
  "permission_level": "full"
}
```

**Time**: 2-3 hours  
**Impact**: 🔥 **HIGH** - Handles complex pages that Jina Reader can't  
**Cost**: $20/month (10,000 requests)

---

### **Phase 3: Add SearXNG (Optional)** (3-4 hours) 🔓

**Docker Setup**:
```yaml
# docker-compose.dev.yml

services:
  searxng:
    image: searxng/searxng:latest
    container_name: laborforge-searxng
    ports:
      - "8080:8080"
    volumes:
      - ./config/searxng:/etc/searxng:rw
    environment:
      - SEARXNG_BASE_URL=http://localhost:8080/
    profiles: ["search"]  # Optional profile like MinIO
```

**Tool Implementation**:
```python
# modules/tools/searxng_tool.py

@tool
def searxng_search(query: str, categories: list = None) -> str:
    """
    Search using self-hosted SearXNG (open-source alternative to Tavily).
    
    Free, privacy-focused metasearch engine.
    """
    searxng_url = os.getenv("SEARXNG_URL", "http://localhost:8080")
    
    params = {
        "q": query,
        "format": "json",
        "categories": ",".join(categories) if categories else "general"
    }
    
    response = requests.get(f"{searxng_url}/search", params=params, timeout=30)
    results = response.json()
    
    # Format similar to Tavily
    formatted = []
    for result in results.get("results", [])[:5]:
        formatted.append({
            "title": result.get("title"),
            "url": result.get("url"),
            "content": result.get("content", "")[:200]
        })
    
    return json.dumps(formatted, indent=2)
```

**Time**: 3-4 hours  
**Impact**: 🔓 **MEDIUM** - Cost savings if doing many searches  
**Cost**: ~$5-10/month hosting

---

## Part 6: Updated Admin Agent Workflow

### **New Instructions for Admin Agent**

```yaml
# imports/ecosystems/admin/agents.yaml (UPDATE)

- name: Admin Agent
  instructions: |
    You are the Admin Agent, responsible for overseeing system operations and platform health.
    
    **PRICING RESEARCH WORKFLOW** (NEW):
    When researching model pricing or capabilities:
    
    1. **Discovery**: Use `tavily_search_tool` to find official pricing pages
       Example: tavily_search("OpenAI GPT-4 pricing per token 2025")
    
    2. **Extraction**: Use `jina_reader` to convert pricing pages to clean markdown
       Example: jina_reader("https://openai.com/pricing")
       
    3. **Parsing**: Extract pricing from markdown (you understand markdown tables)
       - Look for pricing tables
       - Identify input vs output pricing
       - Note any conditions or tiers
    
    4. **Validation**: Sanity check the data
       - Output pricing should be >= input pricing
       - Prices should be reasonable (not $0.00 or $1000/token)
       - Verify pricing is per 1M tokens (convert if needed)
    
    5. **Update**: Use `update_model_capabilities` to store verified pricing
       - Include verification URL
       - Set data_source = "agent_research"
       - Add today's date as last_verified
    
    6. **Document**: Use `save_agent_memory` (category='pricing_research')
       - Record what you found
       - Note any pricing changes
       - Include source URLs
    
    **For complex pages with JavaScript**:
    - Try `jina_reader` first (works 90% of the time)
    - If that fails, request Firecrawl MCP access from admin
    
    **NEVER**:
    - Guess or estimate pricing
    - Use outdated pricing
    - Skip verification URLs
    - Update pricing without checking official sources
  
  tools:
    # Existing tools
    - tavily_search_tool
    - browser_tool
    - wikipedia_tool
    
    # NEW: Web extraction tools
    - jina_reader  # Add this
    
    # Existing model management tools
    - sync_models_from_provider
    - update_model_capabilities
    - get_model_info
    - validate_provider_config
```

---

## Part 7: Comparison Matrix

| Feature | Current (Regex) | Tavily Only | Jina Reader | Firecrawl | Full Stack |
|---------|----------------|-------------|-------------|-----------|------------|
| **Handles HTML changes** | ❌ | ⚠️ | ✅ | ✅ | ✅ |
| **JavaScript support** | ❌ | ❌ | ✅ | ✅ | ✅ |
| **Semantic understanding** | ❌ | ⚠️ | ✅ | ✅ | ✅ |
| **Multi-provider** | ❌ | ✅ | ✅ | ✅ | ✅ |
| **Cost (monthly)** | $0 | ~$50 | $0 | $20 | ~$70 |
| **Maintenance** | High | Low | Low | Low | Low |
| **Reliability** | Very Low | High | High | Very High | Very High |
| **Setup time** | 0 | 0 | 1-2h | 2-3h | 4-6h |
| **Grade** | F | C+ | A- | A | A+ |

---

## Part 8: Recommendations

### **Immediate (This Week)**: ⭐

1. **Add Jina Reader tool** (1-2 hours)
   - Zero cost
   - Massive impact
   - Works immediately
   - Solves 90% of pricing research needs

### **Short-term (Next 2 Weeks)**:

2. **Add Firecrawl MCP server** (2-3 hours)
   - Handles complex JS pages
   - Backup for Jina Reader
   - $20/month well worth it

3. **Create pricing research workflow** (2 hours)
   - Document ideal workflow
   - Add examples to Admin Agent instructions
   - Test with real pricing pages

### **Long-term (Month 2+)**:

4. **Add SearXNG** (optional)
   - Only if doing > 1000 searches/month
   - Cost savings vs. Tavily
   - Maintenance overhead

5. **Scheduled pricing research** (Week 7)
   - Create scheduled task: `modules/scheduler/pricing_research_task.py`
   - Runs daily at 2am
   - Admin Agent researches ALL providers
   - Full automation

---

## Summary

**Current State**: ❌ Brittle regex scraping (Grade: F)  
**Recommended State**: ✅ Agent-based research with Jina Reader + Firecrawl (Grade: A)

**Effort**: 4-6 hours  
**Cost**: $20/month  
**Impact**: 🌟 **TRANSFORMATIVE** - From broken to gold standard

**Answer to Your Questions**:

1. **Is the workflow close to gold standard?** NO - current regex approach is far from gold standard
2. **Should we use an agential system?** YES - agent-based research is the gold standard
3. **Is Tavily enough?** NO - Tavily is good for discovery but not extraction (add Jina Reader)
4. **Open source search option?** YES - SearXNG (but maintenance overhead, only if high volume)
5. **MCP servers available?** YES - Firecrawl, Apify (Firecrawl is best for pricing)
6. **Can it slot into workflow system?** YES - Everything integrates cleanly with existing tools

**Next Step**: Add Jina Reader tool (1-2 hours, zero cost, massive impact)



