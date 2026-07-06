# Web Scraping and Search Libraries for LLM Tools

## **🔍 Existing LLM Web Search Frameworks**

### **1. LangChain Web Search Tools**
```python
# LangChain Community Web Search
from langchain_community.tools import DuckDuckGoSearchRun
from langchain_community.tools import WikipediaQueryRun
from langchain_community.utilities import WikipediaAPIWrapper

# DuckDuckGo (Free, no API key)
search = DuckDuckGoSearchRun()
result = search.run("latest AI news")

# Wikipedia (Free, no API key)
wikipedia = WikipediaQueryRun(api_wrapper=WikipediaAPIWrapper())
result = wikipedia.run("artificial intelligence")
```

### **2. Tavily AI (Paid, but excellent)**
```python
# Tavily Search API - Most comprehensive
from tavily import TavilyClient
client = TavilyClient(api_key="your_key")

# Real-time search with multiple sources
result = client.search(
    query="latest AI developments",
    search_depth="advanced",
    include_domains=["arxiv.org", "nature.com"],
    max_results=10
)
```

### **3. SerpAPI (Google Search)**
```python
# SerpAPI for Google search results
from serpapi import GoogleSearch
search = GoogleSearch({
    "q": "latest AI news",
    "api_key": "your_key"
})
results = search.get_dict()
```

## **🌐 Web Scraping Libraries**

### **1. Selenium (Browser Automation)**
```python
from selenium import webdriver
from selenium.webdriver.chrome.options import Options

# Headless browser for dynamic content
options = Options()
options.add_argument("--headless")
driver = webdriver.Chrome(options=options)
driver.get("https://example.com")
content = driver.page_source
driver.quit()
```

### **2. Playwright (Modern Browser Automation)**
```python
from playwright.sync_api import sync_playwright

with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    page = browser.new_page()
    page.goto("https://example.com")
    content = page.content()
    browser.close()
```

### **3. Scrapy (High-performance scraping)**
```python
import scrapy

class NewsSpider(scrapy.Spider):
    name = 'news'
    start_urls = ['https://news.example.com']
    
    def parse(self, response):
        for article in response.css('article'):
            yield {
                'title': article.css('h2::text').get(),
                'content': article.css('p::text').get()
            }
```

### **4. Newspaper3k (Article extraction)**
```python
from newspaper import Article

# Extract article content from URLs
article = Article('https://example.com/article')
article.download()
article.parse()
print(article.text)
```

## **📰 News APIs**

### **1. NewsAPI (Free tier available)**
```python
import requests

url = "https://newsapi.org/v2/everything"
params = {
    "q": "artificial intelligence",
    "apiKey": "your_key",
    "sortBy": "publishedAt",
    "language": "en"
}
response = requests.get(url, params=params)
articles = response.json()["articles"]
```

### **2. GNews API**
```python
import requests

url = "https://gnews.io/api/v4/search"
params = {
    "q": "AI",
    "token": "your_token",
    "lang": "en",
    "country": "us"
}
response = requests.get(url, params=params)
articles = response.json()["articles"]
```

## **🔧 Recommended Implementation**

### **Option 1: LangChain Community Tools (Free)**
```python
# modules/langchain_tools.py
from langchain_community.tools import DuckDuckGoSearchRun
from langchain_community.tools import WikipediaQueryRun
from langchain_community.utilities import WikipediaAPIWrapper

class RealWebSearchTool(BaseTool):
    name = "web_search"
    description = "Search the web for current information"
    
    def __init__(self):
        self.ddg_search = DuckDuckGoSearchRun()
        self.wikipedia = WikipediaQueryRun(api_wrapper=WikipediaAPIWrapper())
    
    def _run(self, query: str) -> str:
        try:
            # Try DuckDuckGo first
            ddg_result = self.ddg_search.run(query)
            if ddg_result and len(ddg_result) > 50:
                return f"Search results for '{query}':\n\n{ddg_result}"
            
            # Fallback to Wikipedia
            wiki_result = self.wikipedia.run(query)
            if wiki_result:
                return f"Wikipedia results for '{query}':\n\n{wiki_result}"
            
            return f"No results found for '{query}'"
            
        except Exception as e:
            return f"Search failed: {str(e)}"
```

### **Option 2: Tavily + Playwright (Paid but comprehensive)**
```python
# modules/langchain_tools.py
from tavily import TavilyClient
from playwright.sync_api import sync_playwright

class ComprehensiveWebSearchTool(BaseTool):
    name = "web_search"
    description = "Comprehensive web search with content extraction"
    
    def __init__(self):
        self.tavily = TavilyClient(api_key=os.getenv("TAVILY_API_KEY"))
    
    def _run(self, query: str) -> str:
        try:
            # Get search results
            search_result = self.tavily.search(
                query=query,
                search_depth="advanced",
                max_results=5
            )
            
            # Extract content from top results
            content_results = []
            for result in search_result.get("results", [])[:3]:
                url = result.get("url")
                if url:
                    content = self._extract_content(url)
                    if content:
                        content_results.append(f"From {url}:\n{content[:500]}...")
            
            return f"Search results for '{query}':\n\n" + "\n\n".join(content_results)
            
        except Exception as e:
            return f"Search failed: {str(e)}"
    
    def _extract_content(self, url: str) -> str:
        """Extract content from URL using Playwright"""
        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(headless=True)
                page = browser.new_page()
                page.goto(url, timeout=10000)
                content = page.text_content("body")
                browser.close()
                return content
        except:
            return ""
```

## **📦 Dependencies to Add**

### **Free Option (LangChain Community)**
```txt
# docker/requirements.txt
langchain-community>=0.1.0
requests>=2.31.0
beautifulsoup4>=4.12.0
```

### **Comprehensive Option (Tavily + Playwright)**
```txt
# docker/requirements.txt
tavily-python>=0.3.0
playwright>=1.40.0
requests>=2.31.0
beautifulsoup4>=4.12.0
```

## **🎯 Recommended Approach**

### **Phase 1: Implement LangChain Community Tools (Free)**
1. Use `DuckDuckGoSearchRun` for general search
2. Use `WikipediaQueryRun` for knowledge queries
3. Add `requests` + `beautifulsoup4` for URL content extraction

### **Phase 2: Add Playwright for Dynamic Content**
1. Add Playwright for JavaScript-heavy sites
2. Implement content extraction from search results
3. Add caching to avoid repeated requests

### **Phase 3: Consider Tavily for Production**
1. Tavily provides the most comprehensive search
2. Includes content extraction and summarization
3. Better for production use cases

## **🚀 Implementation Priority**

1. **Start with LangChain Community tools** (free, immediate)
2. **Add Playwright** for dynamic content extraction
3. **Consider Tavily** for production if budget allows
4. **Add caching** to improve performance
5. **Implement rate limiting** to avoid API limits 