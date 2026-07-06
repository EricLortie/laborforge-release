"""
Runtime loop: initialize system and start API server.

NOTE: As of 2025-11-12, all scheduling is handled by Celery Beat.
The scheduler_loop has been deprecated and removed.
"""
import sys
import logging

logger = logging.getLogger(__name__)

def main():
    """Main entry point for the runloop."""
    # NOTE: This module is largely deprecated.
    # The API is started via runtime/api.py with uvicorn.
    # All scheduling is handled by Celery Beat.
    from modules.cascading_config import CascadingConfigManager

    try:
        # Get configuration from database
        config_manager = CascadingConfigManager()
        system_settings = config_manager.get_all_settings_for_ecosystem(1)

        if "error" in system_settings:
            logger.error(f"Failed to load system settings: {system_settings['error']}")
            raise RuntimeError(f"Configuration error: {system_settings['error']}")

        # Extract configuration values
        api_host = system_settings.get("api", {}).get("host", "0.0.0.0")
        api_port = system_settings.get("api", {}).get("port", 8000)

        logger.info(f"Starting runloop on {api_host}:{api_port}")

        # Start the API server
        import uvicorn
        uvicorn.run(
            "runtime.api:app",
            host=api_host,
            port=api_port,
            reload=False
        )

    except Exception as e:
        logger.error(f"Failed to start runloop: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
