#!/usr/bin/env python3
"""Test the conversations export API."""
import requests
import json

# Get auth token
login_resp = requests.post('http://127.0.0.1:8000/api/auth/login', json={
    'email': 'admin@laborforge.io',
    'password': 'admin'
})
print(f'Login status: {login_resp.status_code}')
if login_resp.status_code != 200:
    print(f'Login error: {login_resp.text}')
    exit(1)

token = login_resp.json().get('access_token')
headers = {
    'Authorization': f'Bearer {token}',
    'X-Ecosystem-ID': '1'
}

# Test export with limit=5 (json format)
print('\n=== Testing export with limit=5 ===')
resp = requests.get('http://127.0.0.1:8000/api/conversations/export', params={
    'limit': 5,
    'format': 'json',
    'include_messages': 'true'
}, headers=headers)

print(f'Export status: {resp.status_code}')
if resp.status_code == 200:
    data = resp.json()
    print(f'Export metadata: {json.dumps(data.get("export_metadata", {}), indent=2)}')
    print(f'Conversation count: {len(data.get("conversations", []))}')
    print()
    for i, conv in enumerate(data.get('conversations', [])):
        print(f'{i+1}. ID={conv.get("id")} | Type={conv.get("conversation_type")} | Agent={conv.get("agent_name")} | Messages={conv.get("message_count")}')
        title = conv.get("title", "(none)") or "(none)"
        print(f'   Title: {title[:60]}')
        if conv.get('export_warnings'):
            print(f'   WARNINGS: {conv.get("export_warnings")}')
        print()
else:
    print(f'Error: {resp.text[:500]}')

# Test export with limit=100
print('\n=== Testing export with limit=100 ===')
resp2 = requests.get('http://127.0.0.1:8000/api/conversations/export', params={
    'limit': 100,
    'format': 'json',
    'include_messages': 'false'  # metadata only for speed
}, headers=headers)

print(f'Export status: {resp2.status_code}')
if resp2.status_code == 200:
    data2 = resp2.json()
    print(f'Conversation count: {len(data2.get("conversations", []))}')
    print(f'Total messages: {data2.get("export_metadata", {}).get("total_messages", 0)}')
elif resp2.status_code == 422:
    print(f'VALIDATION ERROR (422): {resp2.text}')
else:
    print(f'Error {resp2.status_code}: {resp2.text[:300]}')
