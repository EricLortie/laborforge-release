#!/usr/bin/env python3
"""
Script to fetch pricing data from provider websites.
"""

import sys
import os
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from modules.pricing_scraper import pricing_scraper
import json

def main():
    """Fetch pricing data from all providers."""
    print("Fetching pricing data from provider websites...")
    
    try:
        # Fetch all pricing data
        results = pricing_scraper.fetch_all_pricing()
        
        print("Results:")
        print(json.dumps(results, indent=2))
        
        # Check if we got any data
        if "providers" in results and "gemini" in results["providers"]:
            gemini_data = results["providers"]["gemini"]
            if "models" in gemini_data and gemini_data["models"]:
                print(f"\n✅ Successfully fetched pricing for {len(gemini_data['models'])} Gemini models")
                for model_name, model_data in gemini_data["models"].items():
                    print(f"  - {model_name}: ${model_data.get('input_price_per_1k', 0):.4f}/1k input, ${model_data.get('output_price_per_1k', 0):.4f}/1k output")
            else:
                print("\n⚠️  No structured pricing data found, but raw content was saved")
        else:
            print("\n❌ Failed to fetch pricing data")
            
    except Exception as e:
        print(f"❌ Error fetching pricing data: {e}")
        return 1
    
    return 0

if __name__ == "__main__":
    exit(main()) 