"""
GCP Google Analytics 4 Setup Wizard

Creates and configures GA4 properties for the LaborForge platform using the
Google Analytics Admin API. Supports both system-wide tracking (admin ecosystem)
and ecosystem-specific tracking for multi-tenant deployments.

Prerequisites:
- gcloud CLI installed and authenticated
- Google Analytics Admin API enabled in GCP project
- OAuth consent screen configured (for API access)

Usage via launcher:
    Menu 7: Cloud Operations → Google Analytics Setup
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any, Callable, Optional, Tuple

# Launcher state utilities (from deprecated installer package)
try:
    from installer._deprecated.launcher_app.launcher_state import (
        load_launcher_state,
        save_launcher_state,
        get_state_value,
    )
except ImportError:
    # Fallback stubs if deprecated modules not available
    def load_launcher_state(project_root):
        return {}
    def save_launcher_state(project_root, state):
        pass
    def get_state_value(state, key, default=None):
        return state.get(key, default) if isinstance(state, dict) else default


def _default_gcloud_config_dir() -> Optional[Path]:
    """Find the default gcloud configuration directory."""
    # Check environment override
    env_dir = os.environ.get("CLOUDSDK_CONFIG")
    if env_dir and Path(env_dir).is_dir():
        return Path(env_dir)

    # Default locations
    if sys.platform == "win32":
        appdata = os.environ.get("APPDATA", "")
        if appdata:
            gcloud_path = Path(appdata) / "gcloud"
            if gcloud_path.is_dir():
                return gcloud_path
    else:
        home = Path.home()
        gcloud_path = home / ".config" / "gcloud"
        if gcloud_path.is_dir():
            return gcloud_path

    return None


def _run_gcloud_command(
    args: list[str],
    project_root: Path,
    capture_output: bool = True,
) -> Tuple[bool, str]:
    """Run a gcloud command and return (success, output)."""
    try:
        cmd = ["gcloud"] + args + ["--format=json"]
        result = subprocess.run(
            cmd,
            capture_output=capture_output,
            text=True,
            cwd=str(project_root),
            timeout=60,
        )
        if result.returncode == 0:
            return True, result.stdout
        else:
            return False, result.stderr
    except subprocess.TimeoutExpired:
        return False, "Command timed out"
    except FileNotFoundError:
        return False, "gcloud CLI not found. Please install Google Cloud SDK."
    except Exception as e:
        return False, str(e)


def _check_analytics_api_enabled(project_root: Path, project_id: str) -> Tuple[bool, str]:
    """Check if the Google Analytics Admin API is enabled."""
    success, output = _run_gcloud_command(
        ["services", "list", "--enabled", "--project", project_id, "--filter=name:analyticsadmin.googleapis.com"],
        project_root,
    )
    if success:
        try:
            services = json.loads(output) if output.strip() else []
            if services:
                return True, "Analytics Admin API is enabled"
            return False, "Analytics Admin API is not enabled"
        except json.JSONDecodeError:
            return False, "Could not parse API list response"
    return False, output


def _enable_analytics_api(project_root: Path, project_id: str) -> Tuple[bool, str]:
    """Enable the Google Analytics Admin API."""
    success, output = _run_gcloud_command(
        ["services", "enable", "analyticsadmin.googleapis.com", "--project", project_id],
        project_root,
    )
    if success:
        return True, "Analytics Admin API enabled successfully"
    return False, output


def _list_ga4_accounts(project_root: Path) -> Tuple[bool, list[dict]]:
    """
    List available GA4 accounts using the Analytics Admin API.

    Note: This requires OAuth authentication, not just service account.
    We use gcloud to get an access token and call the API directly.
    """
    # Get access token
    success, token_output = _run_gcloud_command(
        ["auth", "print-access-token"],
        project_root,
    )
    if not success:
        return False, []

    access_token = token_output.strip().strip('"')

    # Call Analytics Admin API
    try:
        import urllib.request
        import urllib.error

        url = "https://analyticsadmin.googleapis.com/v1beta/accounts"
        req = urllib.request.Request(url)
        req.add_header("Authorization", f"Bearer {access_token}")
        req.add_header("Content-Type", "application/json")

        with urllib.request.urlopen(req, timeout=30) as response:
            data = json.loads(response.read().decode())
            accounts = data.get("accounts", [])
            return True, accounts
    except urllib.error.HTTPError as e:
        error_body = e.read().decode() if e.fp else str(e)
        return False, [{"error": f"HTTP {e.code}: {error_body}"}]
    except Exception as e:
        return False, [{"error": str(e)}]


def _list_ga4_properties(project_root: Path, account_id: str) -> Tuple[bool, list[dict]]:
    """List GA4 properties for an account."""
    success, token_output = _run_gcloud_command(
        ["auth", "print-access-token"],
        project_root,
    )
    if not success:
        return False, []

    access_token = token_output.strip().strip('"')

    try:
        import urllib.request
        import urllib.error

        # Account ID should be in format "accounts/123456"
        if not account_id.startswith("accounts/"):
            account_id = f"accounts/{account_id}"

        url = f"https://analyticsadmin.googleapis.com/v1beta/{account_id}/properties"
        req = urllib.request.Request(url)
        req.add_header("Authorization", f"Bearer {access_token}")

        with urllib.request.urlopen(req, timeout=30) as response:
            data = json.loads(response.read().decode())
            properties = data.get("properties", [])
            return True, properties
    except urllib.error.HTTPError as e:
        error_body = e.read().decode() if e.fp else str(e)
        return False, [{"error": f"HTTP {e.code}: {error_body}"}]
    except Exception as e:
        return False, [{"error": str(e)}]


def _list_data_streams(project_root: Path, property_id: str) -> Tuple[bool, list[dict]]:
    """List data streams for a GA4 property to get measurement IDs."""
    success, token_output = _run_gcloud_command(
        ["auth", "print-access-token"],
        project_root,
    )
    if not success:
        return False, []

    access_token = token_output.strip().strip('"')

    try:
        import urllib.request
        import urllib.error

        # Property ID should be in format "properties/123456"
        if not property_id.startswith("properties/"):
            property_id = f"properties/{property_id}"

        url = f"https://analyticsadmin.googleapis.com/v1beta/{property_id}/dataStreams"
        req = urllib.request.Request(url)
        req.add_header("Authorization", f"Bearer {access_token}")

        with urllib.request.urlopen(req, timeout=30) as response:
            data = json.loads(response.read().decode())
            streams = data.get("dataStreams", [])
            return True, streams
    except urllib.error.HTTPError as e:
        error_body = e.read().decode() if e.fp else str(e)
        return False, [{"error": f"HTTP {e.code}: {error_body}"}]
    except Exception as e:
        return False, [{"error": str(e)}]


def _create_ga4_property(
    project_root: Path,
    account_id: str,
    display_name: str,
    timezone: str = "America/Los_Angeles",
    currency: str = "USD",
) -> Tuple[bool, dict]:
    """Create a new GA4 property."""
    success, token_output = _run_gcloud_command(
        ["auth", "print-access-token"],
        project_root,
    )
    if not success:
        return False, {"error": "Could not get access token"}

    access_token = token_output.strip().strip('"')

    try:
        import urllib.request
        import urllib.error

        if not account_id.startswith("accounts/"):
            account_id = f"accounts/{account_id}"

        url = "https://analyticsadmin.googleapis.com/v1beta/properties"

        payload = {
            "parent": account_id,
            "displayName": display_name,
            "timeZone": timezone,
            "currencyCode": currency,
        }

        req = urllib.request.Request(url, data=json.dumps(payload).encode())
        req.add_header("Authorization", f"Bearer {access_token}")
        req.add_header("Content-Type", "application/json")

        with urllib.request.urlopen(req, timeout=30) as response:
            data = json.loads(response.read().decode())
            return True, data
    except urllib.error.HTTPError as e:
        error_body = e.read().decode() if e.fp else str(e)
        return False, {"error": f"HTTP {e.code}: {error_body}"}
    except Exception as e:
        return False, {"error": str(e)}


def _create_web_data_stream(
    project_root: Path,
    property_id: str,
    display_name: str,
    default_uri: str,
) -> Tuple[bool, dict]:
    """Create a web data stream for a GA4 property to get the measurement ID."""
    success, token_output = _run_gcloud_command(
        ["auth", "print-access-token"],
        project_root,
    )
    if not success:
        return False, {"error": "Could not get access token"}

    access_token = token_output.strip().strip('"')

    try:
        import urllib.request
        import urllib.error

        if not property_id.startswith("properties/"):
            property_id = f"properties/{property_id}"

        url = f"https://analyticsadmin.googleapis.com/v1beta/{property_id}/dataStreams"

        payload = {
            "type": "WEB_DATA_STREAM",
            "displayName": display_name,
            "webStreamData": {
                "defaultUri": default_uri,
            },
        }

        req = urllib.request.Request(url, data=json.dumps(payload).encode())
        req.add_header("Authorization", f"Bearer {access_token}")
        req.add_header("Content-Type", "application/json")

        with urllib.request.urlopen(req, timeout=30) as response:
            data = json.loads(response.read().decode())
            return True, data
    except urllib.error.HTTPError as e:
        error_body = e.read().decode() if e.fp else str(e)
        return False, {"error": f"HTTP {e.code}: {error_body}"}
    except Exception as e:
        return False, {"error": str(e)}


def _get_measurement_id_from_stream(stream: dict) -> Optional[str]:
    """Extract the measurement ID (G-XXXXXX) from a data stream."""
    web_data = stream.get("webStreamData", {})
    return web_data.get("measurementId")


def _update_env_file_ga(
    project_root: Path,
    measurement_id: str,
    is_remote: bool = False,
    ssh_user: str = "",
    ssh_host: str = "",
) -> Tuple[bool, str]:
    """Update the .env file with GA measurement ID."""
    env_line = f"GA_MEASUREMENT_ID={measurement_id}"

    if is_remote and ssh_user and ssh_host:
        # Remote update via SSH
        cmd = f'''
if grep -q '^GA_MEASUREMENT_ID=' docker/.env 2>/dev/null; then
    sed -i 's|^GA_MEASUREMENT_ID=.*|{env_line}|' docker/.env
else
    echo '{env_line}' >> docker/.env
fi
'''
        try:
            result = subprocess.run(
                ["ssh", f"{ssh_user}@{ssh_host}", f"cd /opt/laborforge && {cmd}"],
                capture_output=True,
                text=True,
                timeout=30,
            )
            if result.returncode == 0:
                return True, "Remote .env updated"
            return False, result.stderr
        except Exception as e:
            return False, str(e)
    else:
        # Local update
        env_path = project_root / "docker" / ".env"
        if not env_path.exists():
            return False, f".env file not found at {env_path}"

        try:
            content = env_path.read_text()
            lines = content.splitlines()

            # Find and replace or append
            found = False
            for i, line in enumerate(lines):
                if line.startswith("GA_MEASUREMENT_ID="):
                    lines[i] = env_line
                    found = True
                    break

            if not found:
                lines.append(env_line)

            env_path.write_text("\n".join(lines) + "\n")
            return True, "Local .env updated"
        except Exception as e:
            return False, str(e)


def run_gcp_analytics_setup_interactive(
    *,
    project_root: Path,
    get_input: Callable[[str, str], str],
    get_yes_no: Callable[[str, str], bool],
) -> None:
    """
    Interactive wizard for setting up Google Analytics 4 tracking.

    This wizard will:
    1. Check for GCP credentials
    2. Enable the Analytics Admin API if needed
    3. List existing GA4 accounts/properties or create new ones
    4. Create a web data stream to get a measurement ID
    5. Save the configuration to launcher state and .env
    """
    print("\n" + "=" * 60)
    print("    Google Analytics 4 Setup Wizard")
    print("=" * 60)
    print("""
This wizard will configure Google Analytics 4 tracking for LaborForge.

Prerequisites:
- Google Cloud SDK (gcloud) installed and authenticated
- A Google Analytics account (can be created during setup)
- Admin access to the GCP project

The wizard will:
1. Check GCP authentication
2. List or create GA4 properties
3. Create a web data stream for tracking
4. Configure the platform with the measurement ID
""")

    # Load existing state
    state = load_launcher_state(project_root)

    # Check gcloud credentials
    print("\n[1/6] Checking GCP credentials...")
    gcloud_dir = _default_gcloud_config_dir()
    if not gcloud_dir:
        print("    [!] Could not find gcloud configuration directory.")
        print("    Please run: gcloud auth login")
        print("    Then run this wizard again.")
        return

    # Get current project
    success, output = _run_gcloud_command(["config", "get-value", "project"], project_root)
    if success and output.strip():
        default_project = output.strip().strip('"')
        print(f"    Current GCP project: {default_project}")
    else:
        default_project = get_state_value(state, "gcp_project_id", "")

    project_id = get_input(
        f"GCP Project ID [{default_project}]: ",
        default=default_project,
    ).strip() or default_project

    if not project_id:
        print("    [!] GCP Project ID is required.")
        return

    # Check/enable Analytics Admin API
    print("\n[2/6] Checking Analytics Admin API...")
    api_enabled, api_msg = _check_analytics_api_enabled(project_root, project_id)

    if not api_enabled:
        print(f"    {api_msg}")
        enable = get_yes_no("    Enable the Analytics Admin API now? (y/n): ", default="y")
        if enable:
            print("    Enabling API...")
            success, msg = _enable_analytics_api(project_root, project_id)
            if success:
                print(f"    [OK] {msg}")
            else:
                print(f"    [!] Failed: {msg}")
                print("    You can enable it manually at:")
                print(f"    https://console.cloud.google.com/apis/library/analyticsadmin.googleapis.com?project={project_id}")
                return
        else:
            print("    Skipping API enablement. The wizard cannot continue without it.")
            return
    else:
        print(f"    [OK] {api_msg}")

    # List GA4 accounts
    print("\n[3/6] Fetching Google Analytics accounts...")
    success, accounts = _list_ga4_accounts(project_root)

    if not success or not accounts:
        if accounts and "error" in accounts[0]:
            print(f"    [!] Error: {accounts[0]['error']}")
        else:
            print("    [!] No Google Analytics accounts found.")
        print("\n    To create a Google Analytics account:")
        print("    1. Go to https://analytics.google.com/")
        print("    2. Click 'Start measuring' to create an account")
        print("    3. Run this wizard again")
        return

    print(f"    Found {len(accounts)} account(s):")
    for i, account in enumerate(accounts):
        name = account.get("name", "")
        display = account.get("displayName", "Unknown")
        print(f"    [{i+1}] {display} ({name})")

    # Select account
    default_account_idx = "1"
    account_choice = get_input(
        f"Select account number [{default_account_idx}]: ",
        default=default_account_idx,
    ).strip() or default_account_idx

    try:
        account_idx = int(account_choice) - 1
        selected_account = accounts[account_idx]
        account_id = selected_account.get("name", "")
        print(f"    Selected: {selected_account.get('displayName')}")
    except (ValueError, IndexError):
        print("    [!] Invalid selection.")
        return

    # List or create properties
    print("\n[4/6] Fetching GA4 properties...")
    success, properties = _list_ga4_properties(project_root, account_id)

    measurement_id = None
    property_id = None

    if success and properties:
        print(f"    Found {len(properties)} property/properties:")
        for i, prop in enumerate(properties):
            name = prop.get("name", "")
            display = prop.get("displayName", "Unknown")
            print(f"    [{i+1}] {display} ({name})")

        print(f"    [N] Create a new property")

        prop_choice = get_input(
            "Select property number or 'N' for new [1]: ",
            default="1",
        ).strip().upper()

        if prop_choice == "N":
            # Create new property
            prop_name = get_input(
                "Property display name [LaborForge Platform]: ",
                default="LaborForge Platform",
            ).strip() or "LaborForge Platform"

            print(f"    Creating property '{prop_name}'...")
            success, prop_data = _create_ga4_property(
                project_root, account_id, prop_name
            )
            if success:
                property_id = prop_data.get("name", "")
                print(f"    [OK] Created: {property_id}")
            else:
                print(f"    [!] Failed: {prop_data.get('error', 'Unknown error')}")
                return
        else:
            try:
                prop_idx = int(prop_choice) - 1
                selected_prop = properties[prop_idx]
                property_id = selected_prop.get("name", "")
                print(f"    Selected: {selected_prop.get('displayName')}")
            except (ValueError, IndexError):
                print("    [!] Invalid selection.")
                return
    else:
        # No properties, create one
        print("    No properties found. Creating a new one...")
        prop_name = get_input(
            "Property display name [LaborForge Platform]: ",
            default="LaborForge Platform",
        ).strip() or "LaborForge Platform"

        success, prop_data = _create_ga4_property(
            project_root, account_id, prop_name
        )
        if success:
            property_id = prop_data.get("name", "")
            print(f"    [OK] Created: {property_id}")
        else:
            print(f"    [!] Failed: {prop_data.get('error', 'Unknown error')}")
            return

    # Check for existing data streams or create one
    print("\n[5/6] Configuring data stream...")
    success, streams = _list_data_streams(project_root, property_id)

    web_streams = [s for s in (streams or []) if s.get("type") == "WEB_DATA_STREAM"]

    if web_streams:
        print(f"    Found {len(web_streams)} web data stream(s):")
        for i, stream in enumerate(web_streams):
            m_id = _get_measurement_id_from_stream(stream)
            display = stream.get("displayName", "Unknown")
            print(f"    [{i+1}] {display} - Measurement ID: {m_id}")

        print(f"    [N] Create a new data stream")

        stream_choice = get_input(
            "Select stream number or 'N' for new [1]: ",
            default="1",
        ).strip().upper()

        if stream_choice == "N":
            # Create new stream
            stream_name = get_input(
                "Data stream name [LaborForge Web]: ",
                default="LaborForge Web",
            ).strip() or "LaborForge Web"

            # Get domain
            default_domain = get_state_value(state, "gcp_domain", "localhost:5173")
            domain = get_input(
                f"Website domain [{default_domain}]: ",
                default=default_domain,
            ).strip() or default_domain

            # Ensure https://
            if not domain.startswith("http"):
                default_uri = f"https://{domain}"
            else:
                default_uri = domain

            print(f"    Creating data stream for {default_uri}...")
            success, stream_data = _create_web_data_stream(
                project_root, property_id, stream_name, default_uri
            )
            if success:
                measurement_id = _get_measurement_id_from_stream(stream_data)
                print(f"    [OK] Created - Measurement ID: {measurement_id}")
            else:
                print(f"    [!] Failed: {stream_data.get('error', 'Unknown error')}")
                return
        else:
            try:
                stream_idx = int(stream_choice) - 1
                selected_stream = web_streams[stream_idx]
                measurement_id = _get_measurement_id_from_stream(selected_stream)
                print(f"    Selected: {selected_stream.get('displayName')}")
            except (ValueError, IndexError):
                print("    [!] Invalid selection.")
                return
    else:
        # No streams, create one
        print("    No web data streams found. Creating one...")
        stream_name = get_input(
            "Data stream name [LaborForge Web]: ",
            default="LaborForge Web",
        ).strip() or "LaborForge Web"

        default_domain = get_state_value(state, "gcp_domain", "localhost:5173")
        domain = get_input(
            f"Website domain [{default_domain}]: ",
            default=default_domain,
        ).strip() or default_domain

        if not domain.startswith("http"):
            default_uri = f"https://{domain}"
        else:
            default_uri = domain

        success, stream_data = _create_web_data_stream(
            project_root, property_id, stream_name, default_uri
        )
        if success:
            measurement_id = _get_measurement_id_from_stream(stream_data)
            print(f"    [OK] Created - Measurement ID: {measurement_id}")
        else:
            print(f"    [!] Failed: {stream_data.get('error', 'Unknown error')}")
            return

    if not measurement_id:
        print("    [!] Could not obtain measurement ID.")
        return

    # Save configuration
    print("\n[6/6] Saving configuration...")

    # Save to launcher state
    save_launcher_state(project_root, {
        "ga_measurement_id": measurement_id,
        "ga_property_id": property_id,
        "ga_account_id": account_id,
        "gcp_project_id": project_id,
    })
    print(f"    [OK] Saved to launcher state")

    # Update .env file
    update_env = get_yes_no(
        "Update docker/.env with GA_MEASUREMENT_ID? (y/n): ",
        default="y",
    )

    if update_env:
        # Check if we have remote deployment info
        ssh_host = get_state_value(state, "gcp_instance_ip", "")
        ssh_user = get_state_value(state, "ssh_user", "")

        if ssh_host and ssh_user:
            update_remote = get_yes_no(
                f"Also update remote VM ({ssh_host})? (y/n): ",
                default="y",
            )
            if update_remote:
                success, msg = _update_env_file_ga(
                    project_root, measurement_id,
                    is_remote=True, ssh_user=ssh_user, ssh_host=ssh_host
                )
                if success:
                    print(f"    [OK] {msg}")
                else:
                    print(f"    [!] Remote update failed: {msg}")

        # Always update local
        success, msg = _update_env_file_ga(project_root, measurement_id)
        if success:
            print(f"    [OK] {msg}")
        else:
            print(f"    [!] Local update failed: {msg}")

    # Summary
    print("\n" + "=" * 60)
    print("    Setup Complete!")
    print("=" * 60)
    print(f"""
Google Analytics 4 has been configured:

    Measurement ID: {measurement_id}
    Property ID:    {property_id}
    Account ID:     {account_id}

To apply the configuration:

    1. For local development:
       - Restart the frontend container
       - The GA tracking code will load automatically

    2. For production:
       - SSH to your GCP VM
       - Run: docker compose -f docker/docker-compose.yml restart frontend
       - Or use the launcher: Menu 7 → GCP VM Manage → Restart

    3. To configure in the UI:
       - Go to Settings → Ecosystem Settings
       - Enter the measurement ID in the Analytics section
       - Save changes

The system-wide tracking ID should be set on the admin ecosystem.
Ecosystem-specific tracking can be configured per-tenant.
""")


def run_gcp_analytics_setup_from_env(
    project_root: Path,
    measurement_id: str,
) -> Tuple[bool, str]:
    """
    Non-interactive setup for CI/CD pipelines.

    Validates and saves a measurement ID from environment variables.
    """
    if not measurement_id:
        return False, "GA_MEASUREMENT_ID environment variable not set"

    if not measurement_id.startswith("G-"):
        return False, f"Invalid measurement ID format: {measurement_id} (must start with G-)"

    # Save to launcher state
    save_launcher_state(project_root, {
        "ga_measurement_id": measurement_id,
    })

    # Update .env
    success, msg = _update_env_file_ga(project_root, measurement_id)
    if not success:
        return False, f"Failed to update .env: {msg}"

    return True, f"Configured GA measurement ID: {measurement_id}"


def auto_setup_ga_for_ecosystems(
    project_root: Path,
    ecosystems: list[dict],
    base_domain: str = "laborforge.io",
    ga_account_id: Optional[str] = None,
    environment: Optional[str] = None,
) -> dict[str, str]:
    """
    Automatically create GA4 properties and data streams for each ecosystem.

    This function is called during the seed flow to automatically provision
    GA tracking for all ecosystems without user interaction.

    Args:
        project_root: Path to the project root
        ecosystems: List of ecosystem dicts with 'id', 'name', 'slug' keys
        base_domain: Base domain for the platform (e.g., "laborforge.io")
        ga_account_id: Optional GA account ID. If not provided, uses first available.
        environment: Environment name (e.g., "production", "development").
                     If not provided, reads from ENVIRONMENT env var.

    Returns:
        Dict mapping ecosystem slug to measurement ID (e.g., {"admin": "G-XXXXX"})
    """
    import logging
    logger = logging.getLogger(__name__)

    # Determine environment for property naming
    if not environment:
        environment = os.environ.get("ENVIRONMENT", "development").strip().lower()

    # Normalize and title-case for display
    env_display = environment.title()  # "Production" or "Development"
    logger.info(f"GA auto-setup running for environment: {env_display}")

    results: dict[str, str] = {}

    # Check if gcloud is available and authenticated
    success, token_output = _run_gcloud_command(
        ["auth", "print-access-token"],
        project_root,
    )
    if not success:
        logger.warning("GCP not authenticated - skipping automatic GA setup")
        logger.info("To enable automatic GA: run 'gcloud auth login' and try again")
        return results

    access_token = token_output.strip().strip('"')
    if not access_token or access_token == "null":
        logger.warning("No valid GCP access token - skipping automatic GA setup")
        return results

    # Get GA accounts
    success, accounts = _list_ga4_accounts(project_root)
    if not success or not accounts:
        if accounts and isinstance(accounts, list) and accounts and "error" in accounts[0]:
            logger.warning(f"GA API error: {accounts[0].get('error')}")
        else:
            logger.warning("No Google Analytics accounts found - skipping GA setup")
            logger.info("Create a GA account at https://analytics.google.com/ first")
        return results

    # Use provided account or first available
    if ga_account_id:
        account_id = ga_account_id if ga_account_id.startswith("accounts/") else f"accounts/{ga_account_id}"
    else:
        account_id = accounts[0].get("name", "")

    if not account_id:
        logger.warning("Could not determine GA account ID")
        return results

    logger.info(f"Using GA account: {account_id}")

    # Get existing properties to avoid duplicates
    success, existing_properties = _list_ga4_properties(project_root, account_id)
    existing_by_name: dict[str, dict] = {}
    if success and existing_properties:
        for prop in existing_properties:
            display_name = prop.get("displayName", "")
            existing_by_name[display_name] = prop

    # Process each ecosystem
    for eco in ecosystems:
        eco_slug = eco.get("slug", "")
        eco_name = eco.get("name", eco_slug)
        eco_id = eco.get("id")

        if not eco_slug:
            continue

        # Generate property name based on ecosystem + environment
        # Environment is appended to prevent dev/prod from sharing properties
        if eco_slug == "admin":
            property_name = f"LaborForge Platform ({env_display})"
            stream_name = f"LaborForge Platform Web ({env_display})"
            domain = base_domain
        else:
            # Title case the name
            display_name = eco_name.replace("-", " ").replace("_", " ").title()
            property_name = f"LaborForge - {display_name} ({env_display})"
            stream_name = f"{display_name} Web ({env_display})"
            # Subdomains for non-admin ecosystems (or same domain with path)
            domain = base_domain

        logger.info(f"Setting up GA for ecosystem '{eco_slug}' -> {property_name}")

        # Check if property already exists
        property_id = None
        if property_name in existing_by_name:
            property_id = existing_by_name[property_name].get("name")
            logger.info(f"  Found existing property: {property_id}")
        else:
            # Create new property
            success, prop_data = _create_ga4_property(
                project_root,
                account_id,
                property_name,
                timezone="America/Los_Angeles",
                currency="USD",
            )
            if success:
                property_id = prop_data.get("name", "")
                logger.info(f"  Created property: {property_id}")
            else:
                error_msg = prop_data.get("error", "Unknown error")
                logger.warning(f"  Failed to create property: {error_msg}")
                continue

        if not property_id:
            continue

        # Check for existing data stream or create one
        success, streams = _list_data_streams(project_root, property_id)
        web_streams = [s for s in (streams or []) if s.get("type") == "WEB_DATA_STREAM"]

        measurement_id = None
        if web_streams:
            # Use existing stream
            measurement_id = _get_measurement_id_from_stream(web_streams[0])
            logger.info(f"  Found existing stream: {measurement_id}")
        else:
            # Create new stream
            default_uri = f"https://{domain}"
            success, stream_data = _create_web_data_stream(
                project_root,
                property_id,
                stream_name,
                default_uri,
            )
            if success:
                measurement_id = _get_measurement_id_from_stream(stream_data)
                logger.info(f"  Created stream: {measurement_id}")
            else:
                error_msg = stream_data.get("error", "Unknown error")
                logger.warning(f"  Failed to create stream: {error_msg}")
                continue

        if measurement_id:
            results[eco_slug] = measurement_id

    # Save platform-wide ID to launcher state (admin ecosystem ID)
    if "admin" in results:
        save_launcher_state(project_root, {
            "ga_measurement_id": results["admin"],
            "ga_account_id": account_id,
        })

    logger.info(f"GA auto-setup complete: {len(results)} ecosystems configured")
    return results


def check_gcp_ga_available(project_root: Path) -> Tuple[bool, str]:
    """
    Check if GCP credentials and GA API are available for auto-setup.

    Returns:
        Tuple of (available, message)
    """
    # Check gcloud auth
    success, output = _run_gcloud_command(
        ["auth", "print-access-token"],
        project_root,
    )
    if not success:
        return False, "GCP not authenticated (run 'gcloud auth login')"

    token = output.strip().strip('"')
    if not token or token == "null":
        return False, "No valid GCP access token"

    # Check for GA accounts
    success, accounts = _list_ga4_accounts(project_root)
    if not success or not accounts:
        if accounts and isinstance(accounts, list) and accounts and "error" in accounts[0]:
            return False, f"GA API error: {accounts[0].get('error')}"
        return False, "No Google Analytics accounts found"

    return True, f"GCP ready with {len(accounts)} GA account(s)"


# Entry point for testing
if __name__ == "__main__":
    def _test_input(prompt: str, default: str = "") -> str:
        return input(prompt) or default

    def _test_yes_no(prompt: str, default: str = "n") -> bool:
        response = input(prompt).strip().lower() or default.lower()
        return response in ("y", "yes")

    run_gcp_analytics_setup_interactive(
        project_root=Path(__file__).parent.parent.parent.parent,
        get_input=_test_input,
        get_yes_no=_test_yes_no,
    )
