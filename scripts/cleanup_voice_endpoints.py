#!/usr/bin/env python3
"""
Cleanup script to remove unused voice analytics endpoints from admin.py
Removes lines 1893-2116 (8 voice endpoints, ~224 lines)
"""

def cleanup_voice_endpoints():
    file_path = "modules/api/admin.py"
    
    with open(file_path, 'r', encoding='utf-8') as f:
        lines = f.readlines()
    
    print(f"Original file: {len(lines)} lines")
    
    # Delete lines 1893-2116 (0-indexed: 1892-2115)
    # This removes all 8 voice analytics endpoints
    del lines[1892:2116]
    
    with open(file_path, 'w', encoding='utf-8') as f:
        f.writelines(lines)
    
    print(f"After cleanup: {len(lines)} lines")
    print(f"Deleted: {2116-1892} lines of unused voice analytics code")
    print("✅ Voice analytics endpoints removed successfully")

if __name__ == "__main__":
    cleanup_voice_endpoints()

