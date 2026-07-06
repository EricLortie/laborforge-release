#!/usr/bin/env python3
"""
Simple test script for the LaborForge installer.
"""

import sys
from pathlib import Path

def test_installer_import():
    """Test that the installer can be imported."""
    try:
        from installer.core.installer import LaborForgeInstaller
        from installer.core.config import InstallerConfig
        from installer.cli.main import app
        print("✅ All installer modules imported successfully")
        return True
    except ImportError as e:
        print(f"❌ Import error: {e}")
        return False

def test_installer_creation():
    """Test that the installer can be created."""
    try:
        from installer.core.installer import LaborForgeInstaller
        installer = LaborForgeInstaller()
        print("✅ Installer created successfully")
        print(f"   Project root: {installer.project_root}")
        print(f"   Config: {installer.config}")
        return True
    except Exception as e:
        print(f"❌ Installer creation error: {e}")
        return False

def test_config_loading():
    """Test that configuration can be loaded."""
    try:
        from installer.core.config import InstallerConfig
        config = InstallerConfig()
        print("✅ Default configuration loaded successfully")
        print(f"   Profiles: {list(config.profiles.keys())}")
        print(f"   Logging level: {config.logging.level}")
        return True
    except Exception as e:
        print(f"❌ Configuration loading error: {e}")
        return False

def main():
    """Run all tests."""
    print("🧪 Testing LaborForge Installer...")
    print("=" * 50)
    
    tests = [
        ("Module Import", test_installer_import),
        ("Installer Creation", test_installer_creation),
        ("Configuration Loading", test_config_loading),
    ]
    
    passed = 0
    total = len(tests)
    
    for test_name, test_func in tests:
        print(f"\n🔍 {test_name}...")
        if test_func():
            passed += 1
        else:
            print(f"❌ {test_name} failed")
    
    print("\n" + "=" * 50)
    print(f"📊 Test Results: {passed}/{total} passed")
    
    if passed == total:
        print("🎉 All tests passed! Installer is ready to use.")
        print("\n💡 You can now run:")
        print("   python -m installer --help")
        print("   python installer/cli.py --help")
    else:
        print("⚠️ Some tests failed. Please check the errors above.")
        sys.exit(1)

if __name__ == "__main__":
    main() 