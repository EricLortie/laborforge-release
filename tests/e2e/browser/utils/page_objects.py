"""
Page Object Model utilities for Playwright E2E tests
Provides reusable page interaction helpers for common UI patterns
"""

from playwright.sync_api import Page, expect


def _pick_first_working_locator(primary, fallback):
    """
    Playwright Python does not support `.or(...)` because `or` is a Python keyword.
    Pick the first locator that matches at least one element.
    """
    try:
        if primary.count() > 0:
            return primary
    except Exception:
        pass
    return fallback


class BasePage:
    """Base page object with common functionality."""

    def __init__(self, page: Page):
        self.page = page

    def navigate_to(self, path: str):
        """Navigate to a relative path."""
        self.page.goto(path)
        self.page.wait_for_load_state('networkidle')
        return self

    def wait_for_loading(self):
        """Wait for loading states to complete."""
        # Adjust selectors based on your app's loading indicators
        loading_selectors = [
            '[data-testid="loading"]',
            '[data-testid="spinner"]',
            '.loading',
            '.spinner'
        ]

        for selector in loading_selectors:
            try:
                self.page.wait_for_selector(selector, state='hidden', timeout=5000)
            except:
                continue  # Selector might not exist, continue

    def click_button(self, text: str = None, test_id: str = None):
        """Click a button by text or test ID."""
        if test_id:
            locator = self.page.locator(f'[data-testid="{test_id}"]')
        elif text:
            locator = self.page.locator(f'text={text}')
        else:
            raise ValueError("Must provide either text or test_id")

        locator.click()
        return self

    def fill_input(self, selector: str, value: str):
        """Fill an input field."""
        self.page.locator(selector).fill(value)
        return self


class LoginPage(BasePage):
    """Page object for login/authentication flow."""

    def login(self, email: str, password: str):
        """Perform login with email and password."""
        # Adjust selectors based on your login form
        email_input = _pick_first_working_locator(
            self.page.locator('input[type="email"]'),
            self.page.locator('[data-testid="email-input"]'),
        )
        password_input = _pick_first_working_locator(
            self.page.locator('input[type="password"]'),
            self.page.locator('[data-testid="password-input"]'),
        )
        login_button = _pick_first_working_locator(
            self.page.locator('button[type="submit"]'),
            self.page.locator('[data-testid="login-button"]'),
        )

        email_input.fill(email)
        password_input.fill(password)
        login_button.click()

        # Wait for successful login
        self.page.wait_for_load_state('networkidle')
        return DashboardPage(self.page)

    def login_as_admin(self):
        """Login as admin user (requires env vars)."""
        import os
        email = os.getenv("PYTEST_E2E_LOGIN_EMAIL", "").strip()
        password = os.getenv("PYTEST_E2E_LOGIN_PASSWORD", "").strip()

        if not email or not password:
            raise ValueError("E2E login credentials not configured")

        return self.login(email, password)


class DashboardPage(BasePage):
    """Page object for the main dashboard."""

    def verify_loaded(self):
        """Verify dashboard is loaded."""
        # Adjust based on dashboard content
        expect(
            _pick_first_working_locator(
                self.page.locator('[data-testid="dashboard"]'),
                self.page.locator('text=Dashboard'),
            )
        ).to_be_visible()
        return self

    def navigate_to_agents(self):
        """Navigate to agents page."""
        self.click_button(test_id="agents-nav")
        return AgentsPage(self.page)

    def navigate_to_chat(self):
        """Navigate to chat page."""
        self.click_button(test_id="chat-nav")
        return ChatPage(self.page)

    def navigate_to_monitoring(self):
        """Navigate to monitoring page."""
        self.click_button(test_id="monitoring-nav")
        return MonitoringPage(self.page)


class AgentsPage(BasePage):
    """Page object for agents management."""

    def verify_loaded(self):
        """Verify agents page is loaded."""
        expect(
            _pick_first_working_locator(
                self.page.locator('[data-testid="agents-page"]'),
                self.page.locator('text=Agents'),
            )
        ).to_be_visible()
        return self

    def create_agent(self, name: str, persona: str = None):
        """Create a new agent."""
        self.click_button(test_id="create-agent-button")

        # Fill agent form - adjust selectors based on your form
        name_input = self.page.locator('[data-testid="agent-name-input"]')
        name_input.fill(name)

        if persona:
            persona_input = self.page.locator('[data-testid="agent-persona-input"]')
            persona_input.fill(persona)

        self.click_button(test_id="save-agent-button")
        self.wait_for_loading()
        return self

    def select_agent(self, agent_name: str):
        """Select an agent by name."""
        self.page.locator(f'text={agent_name}').click()
        return AgentDetailPage(self.page)


class AgentDetailPage(BasePage):
    """Page object for individual agent details."""

    def verify_loaded(self):
        """Verify agent detail page is loaded."""
        expect(
            _pick_first_working_locator(
                self.page.locator('[data-testid="agent-detail"]'),
                self.page.locator('[data-testid="agent-info"]'),
            )
        ).to_be_visible()
        return self

    def start_conversation(self):
        """Start a conversation with the agent."""
        self.click_button(test_id="start-conversation")
        return ChatPage(self.page)


class ChatPage(BasePage):
    """Page object for chat interface."""

    def verify_loaded(self):
        """Verify chat page is loaded."""
        expect(
            _pick_first_working_locator(
                self.page.locator('[data-testid="chat-interface"]'),
                self.page.locator('[data-testid="chat-container"]'),
            )
        ).to_be_visible()
        return self

    def send_message(self, message: str):
        """Send a message in chat."""
        # Adjust selectors based on your chat input
        input_field = _pick_first_working_locator(
            self.page.locator('[data-testid="chat-input"]'),
            self.page.locator('[data-testid="message-input"]'),
        )
        send_button = _pick_first_working_locator(
            self.page.locator('[data-testid="send-button"]'),
            self.page.locator('button[type="submit"]'),
        )

        input_field.fill(message)
        send_button.click()

        # Wait for response
        self.page.wait_for_selector('[data-testid="message-response"]', timeout=10000)
        return self

    def verify_response_received(self):
        """Verify that a response was received."""
        expect(self.page.locator('[data-testid="message-response"]').first).to_be_visible()
        return self


class MonitoringPage(BasePage):
    """Page object for monitoring dashboard."""

    def verify_loaded(self):
        """Verify monitoring page is loaded."""
        expect(
            _pick_first_working_locator(
                self.page.locator('[data-testid="monitoring-dashboard"]'),
                self.page.locator('text=Monitoring'),
            )
        ).to_be_visible()
        return self

    def select_tab(self, tab_name: str):
        """Select a monitoring tab."""
        self.page.locator(f'[data-testid="tab-{tab_name}"]').click()
        return self

    def verify_metrics_displayed(self):
        """Verify that metrics are displayed."""
        expect(
            _pick_first_working_locator(
                self.page.locator('[data-testid="metrics-container"]'),
                self.page.locator('[data-testid="metrics-panel"]'),
            )
        ).to_be_visible()
        return self

