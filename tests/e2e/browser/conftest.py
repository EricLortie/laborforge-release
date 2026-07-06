# Browser E2E test conftest.py - Playwright integration with existing pytest fixtures
# Extends tests/e2e/conftest.py with Playwright page fixtures

import pytest
import os
from playwright.sync_api import Page, BrowserContext
from typing import Generator


def _pick_first_working_locator(primary, fallback):
    """
    Playwright Python does not allow `.or(...)` because `or` is a Python keyword.
    Use a tiny helper instead.
    """
    try:
        if primary.count() > 0:
            return primary
    except Exception:
        pass
    return fallback


@pytest.fixture(scope="session")
def browser_context_args(browser_context_args, tmp_path_factory):
    """Configure browser context for E2E tests."""
    return {
        **browser_context_args,
        # Use persistent auth state if available
        "storage_state": "tests/e2e/browser/.auth/user.json" if os.path.exists("tests/e2e/browser/.auth/user.json") else None,
        # Additional context args for E2E testing
        "viewport": {"width": 1280, "height": 720},
        "record_video_dir": tmp_path_factory.mktemp("videos") if os.getenv("PW_VIDEO") else None,
    }


@pytest.fixture(scope="function")
def page(context: BrowserContext) -> Generator[Page, None, None]:
    """Create a new page for each test."""
    page = context.new_page()
    yield page
    # Cleanup happens automatically


@pytest.fixture(scope="function")
def authenticated_page(page: Page, e2e_client) -> Generator[Page, None, None]:
    """Page fixture with authenticated session using existing E2E client."""
    # If we have a stored auth state, it should already be loaded
    # Otherwise, perform manual authentication
    try:
        # Check if we're logged in by looking for a logout button or user menu
        logout_button = _pick_first_working_locator(
            page.locator('text=Logout'),
            page.locator('[data-testid="logout-button"]'),
        )
        user_menu = _pick_first_working_locator(
            page.locator('[data-testid="user-menu"]'),
            page.locator('[data-testid="profile-menu"]'),
        )

        if not logout_button.is_visible() and not user_menu.is_visible():
            # Perform authentication
            # This assumes a login page - adjust based on your actual auth flow
            login_url = "/discover"  # Adjust based on your login page URL

            if not page.url.endswith(login_url):
                page.goto(login_url)

            # Get credentials from environment (same as pytest fixtures)
            email = os.getenv("PYTEST_E2E_LOGIN_EMAIL", "").strip()
            password = os.getenv("PYTEST_E2E_LOGIN_PASSWORD", "").strip()

            if email and password:
                # Fill login form - adjust selectors based on your login form
                email_input = _pick_first_working_locator(
                    page.locator('input[type="email"]'),
                    page.locator('[data-testid="email-input"]'),
                )
                password_input = _pick_first_working_locator(
                    page.locator('input[type="password"]'),
                    page.locator('[data-testid="password-input"]'),
                )
                login_button = _pick_first_working_locator(
                    page.locator('button[type="submit"]'),
                    page.locator('[data-testid="login-button"]'),
                )

                email_input.fill(email)
                password_input.fill(password)
                login_button.click()

                # Wait for navigation or success indicator
                page.wait_for_load_state('networkidle')

                # Save auth state for future tests
                page.context.storage_state(path="tests/e2e/browser/.auth/user.json")

    except Exception as e:
        # If auth fails, continue without authentication
        # Individual tests can handle this or be skipped
        pass

    yield page


@pytest.fixture(scope="function")
def ecosystem_context(page: Page, e2e_ecosystem) -> Page:
    """Page fixture with ecosystem context set."""
    # Set ecosystem in session storage or URL params
    # Adjust based on how your app handles ecosystem selection
    ecosystem_id = e2e_ecosystem["id"]

    # You might need to navigate to set the ecosystem context
    # This depends on your app's routing and state management
    page.evaluate(f"sessionStorage.setItem('currentEcosystemId', '{ecosystem_id}')")

    return page


# Note: E2E fixtures from tests/e2e/conftest.py are inherited via pytest's conftest hierarchy

