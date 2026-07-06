#!/usr/bin/env python3
"""
Test script to check scheduler endpoint functionality
"""

import requests
import json

def test_scheduler_endpoint():
    """Test the scheduler endpoint"""
    # Use internal Docker network address
    base_url = "http://localhost:8080"
    
    # Test 1: Check if the endpoint exists
    print("Testing scheduler endpoint...")
    try:
        response = requests.get(f"{base_url}/api/scheduler/tasks", timeout=10)
        print(f"Status Code: {response.status_code}")
        print(f"Response: {response.text}")
    except Exception as e:
        print(f"Error: {e}")
    
    # Test 2: Check if the API is running at all
    print("\nTesting basic API health...")
    try:
        response = requests.get(f"{base_url}/health", timeout=10)
        print(f"Health Status Code: {response.status_code}")
        print(f"Health Response: {response.text}")
    except Exception as e:
        print(f"Health Error: {e}")
    
    # Test 3: Check if tasks endpoint works
    print("\nTesting tasks endpoint...")
    try:
        response = requests.get(f"{base_url}/api/tasks", timeout=10)
        print(f"Tasks Status Code: {response.status_code}")
        print(f"Tasks Response: {response.text}")
    except Exception as e:
        print(f"Tasks Error: {e}")

if __name__ == "__main__":
    test_scheduler_endpoint() 