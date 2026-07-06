"""
Pricing Data Scraper
Fetches pricing information from provider websites and saves it locally.
"""

import os
import json
import logging
import requests
from datetime import datetime, timezone
from typing import Dict, List, Optional
from urllib.parse import urljoin, urlparse
import re

logger = logging.getLogger(__name__)

class PricingScraper:
    """Scrapes pricing data from provider websites."""
    
    def __init__(self):
        self.data_dir = "data/pricing"
        os.makedirs(self.data_dir, exist_ok=True)
        
    def fetch_gemini_pricing(self) -> Dict:
        """Fetch Gemini pricing data from Google's pricing page."""
        url = "https://ai.google.dev/gemini-api/docs/pricing"
        
        try:
            logger.info(f"Fetching Gemini pricing from: {url}")
            
            headers = {
                'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36'
            }
            
            response = requests.get(url, headers=headers, timeout=30)
            response.raise_for_status()
            
            content = response.text
            
            # Save raw content
            raw_file = os.path.join(self.data_dir, "gemini_pricing_raw.html")
            with open(raw_file, 'w', encoding='utf-8') as f:
                f.write(content)
            
            # Extract pricing data
            pricing_data = self._extract_gemini_pricing(content)
            
            # Save structured data
            structured_file = os.path.join(self.data_dir, "gemini_pricing.json")
            with open(structured_file, 'w', encoding='utf-8') as f:
                json.dump(pricing_data, f, indent=2)
            
            logger.info(f"Successfully fetched Gemini pricing data")
            return pricing_data
            
        except Exception as e:
            logger.error(f"Failed to fetch Gemini pricing: {e}")
            return {"error": str(e), "models": {}}
    
    def _extract_gemini_pricing(self, html_content: str) -> Dict:
        """Extract pricing data from Gemini pricing page HTML."""
        pricing_data = {
            "provider": "gemini",
            "source_url": "https://ai.google.dev/gemini-api/docs/pricing",
            "fetched_at": datetime.now(timezone.utc).isoformat(),
            "models": {}
        }
        
        try:
            # Extract model pricing tables
            # Look for table patterns that contain pricing information
            table_pattern = r'<table[^>]*>.*?</table>'
            tables = re.findall(table_pattern, html_content, re.DOTALL | re.IGNORECASE)
            
            for table in tables:
                # Look for model names and pricing
                model_pattern = r'Gemini\s+[\d\.]+\s+(Pro|Flash|Flash-Lite|Flash-8B)'
                models = re.findall(model_pattern, table, re.IGNORECASE)
                
                for model in models:
                    model_name = f"gemini-{model.lower()}"
                    
                    # Extract pricing information
                    pricing_info = self._extract_model_pricing(table, model_name)
                    if pricing_info:
                        pricing_data["models"][model_name] = pricing_info
            
            # If no structured data found, save the raw content for manual processing
            if not pricing_data["models"]:
                pricing_data["raw_content"] = html_content[:10000]  # First 10k chars for debugging
                logger.warning("No structured pricing data found, saved raw content")
            
        except Exception as e:
            logger.error(f"Error extracting Gemini pricing: {e}")
            pricing_data["error"] = str(e)
        
        return pricing_data
    
    def _extract_model_pricing(self, table_html: str, model_name: str) -> Optional[Dict]:
        """Extract pricing for a specific model from table HTML."""
        try:
            # Look for pricing patterns in the table
            pricing_pattern = r'\$[\d,]+\.?\d*'
            prices = re.findall(pricing_pattern, table_html)
            
            if prices:
                # Convert prices to float
                numeric_prices = []
                for price in prices:
                    try:
                        clean_price = price.replace('$', '').replace(',', '')
                        numeric_prices.append(float(clean_price))
                    except ValueError:
                        continue
                
                if numeric_prices:
                    return {
                        "model_name": model_name,
                        "prices_found": prices,
                        "numeric_prices": numeric_prices,
                        "input_price_per_1k": numeric_prices[0] if numeric_prices else 0.0,
                        "output_price_per_1k": numeric_prices[1] if len(numeric_prices) > 1 else 0.0,
                        "extracted_at": datetime.now(timezone.utc).isoformat()
                    }
            
            return None
            
        except Exception as e:
            logger.error(f"Error extracting pricing for {model_name}: {e}")
            return None
    
    def fetch_all_pricing(self) -> Dict:
        """Fetch pricing data from all supported providers."""
        results = {
            "fetched_at": datetime.now(timezone.utc).isoformat(),
            "providers": {}
        }
        
        # Fetch Gemini pricing
        gemini_data = self.fetch_gemini_pricing()
        results["providers"]["gemini"] = gemini_data
        
        # Save combined results
        combined_file = os.path.join(self.data_dir, "all_pricing.json")
        with open(combined_file, 'w', encoding='utf-8') as f:
            json.dump(results, f, indent=2)
        
        logger.info(f"Fetched pricing data for {len(results['providers'])} providers")
        return results
    
    def get_cached_pricing(self, provider: str = None) -> Dict:
        """Get cached pricing data."""
        try:
            if provider:
                file_path = os.path.join(self.data_dir, f"{provider}_pricing.json")
            else:
                file_path = os.path.join(self.data_dir, "all_pricing.json")
            
            if os.path.exists(file_path):
                with open(file_path, 'r', encoding='utf-8') as f:
                    return json.load(f)
            else:
                return {"error": "No cached pricing data found"}
                
        except Exception as e:
            logger.error(f"Error loading cached pricing: {e}")
            return {"error": str(e)}

# Global pricing scraper instance
pricing_scraper = PricingScraper() 