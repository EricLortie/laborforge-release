# Testing Guide

This document covers the testing strategy and tools used in the LaborForge platform.

## Overview

LaborForge uses a multi-layered testing approach:

- **Unit Tests**: Fast, isolated tests using pytest
- **Integration Tests**: API and database integration using pytest + TestClient
- **End-to-End Tests**: Browser-based testing using Playwright
- **Visual Regression Tests**: UI component testing using Storybook + Chromatic

## Playwright E2E Testing

Playwright provides browser-based end-to-end testing that simulates real user interactions.

### Setup

1. **Dependencies**: Playwright is installed via `docker/requirements.txt` (Python) and `frontend/package.json` (Node.js)

2. **Configuration**: `playwright.config.ts` in the project root configures:
   - Test directory: `tests/e2e/browser/`
   - Multiple browsers: Chromium, Firefox, WebKit
   - Base URL: `http://localhost:3000`
   - Authentication state persistence

3. **Test Structure**:
   ```
   tests/e2e/browser/
   ├── global-setup.ts          # Authentication setup
   ├── conftest.py              # Pytest fixtures integration
   ├── utils/
   │   └── page_objects.py      # Page object models
   └── test_*.spec.ts          # Test files
   ```

### Writing Tests

#### Basic Test Structure

```typescript
import { test, expect } from '@playwright/test';
import { LoginPage, DashboardPage } from './utils/page_objects';

test.describe('Authentication Flow', () => {
  test('should login and logout successfully', async ({ authenticated_page }) => {
    const dashboardPage = new DashboardPage(authenticated_page);

    // Navigate and verify
    await dashboardPage.verify_loaded();

    // Test logout
    await dashboardPage.click_button('Logout');
    await expect(authenticated_page).to_have_url(/.*\/discover/);
  });
});
```

#### Page Objects

Use page objects for reusable UI interactions:

```typescript
class AgentsPage extends BasePage {
  async create_agent(name: string, persona?: string) {
    await this.click_button('Create Agent');
    // Fill form and submit
    await this.click_button('Save');
    await this.wait_for_loading();
    return this;
  }
}
```

#### Fixtures

Playwright tests integrate with existing pytest fixtures:

```typescript
// conftest.py
@pytest.fixture(scope="function")
def authenticated_page(page: Page, e2e_client) -> Generator[Page, None, None]:
    # Perform authentication using existing e2e_client fixture
    # Save auth state for reuse
    yield page
```

### Running Tests

#### Local Development

```bash
# Install browsers (one-time setup)
playwright install

# Run all tests
npm run playwright

# Run specific test
npx playwright test test_authentication_flow.spec.ts

# Run with UI mode
npx playwright test --ui

# Debug mode
npx playwright test --debug
```

#### CI/CD

Tests run automatically in GitHub Actions:

```yaml
- name: Run Playwright tests
  run: npx playwright test
  env:
    PYTEST_E2E_LOGIN_EMAIL: ${{ secrets.PYTEST_E2E_LOGIN_EMAIL }}
    PYTEST_E2E_LOGIN_PASSWORD: ${{ secrets.PYTEST_E2E_LOGIN_PASSWORD }}
```

### Best Practices

1. **Use Page Objects**: Encapsulate UI interactions for reusability
2. **Avoid Flaky Tests**: Use `waitForLoadState()` and proper selectors
3. **Test Critical Paths**: Focus on high-value user journeys
4. **Mobile Testing**: Include mobile viewport tests
5. **Authentication**: Use persistent auth state for performance
6. **Data Isolation**: Each test should be independent

### Test Categories

- **Authentication**: Login, logout, session management
- **Agent Management**: Create, edit, delete agents
- **Chat Interface**: Send messages, receive responses
- **Monitoring**: Navigate dashboards, verify metrics
- **Multi-Agent**: Workflow and agent collaboration scenarios

### Debugging

#### Visual Debugging

```typescript
// Take screenshot on failure
await page.screenshot({ path: 'debug.png' });

// Record video
test.use({ video: 'retain-on-failure' });
```

#### Network Inspection

```typescript
// Log network requests
page.on('request', request => console.log(request.url()));
page.on('response', response => console.log(response.status()));
```

#### Browser DevTools

```typescript
// Open DevTools
await page.pause();
```

## Storybook + Chromatic

Storybook provides isolated component testing with Chromatic for visual regression.

### Component Stories

```typescript
// ComponentName.stories.tsx
import type { Meta, StoryObj } from '@storybook/react';
import { ComponentName } from './ComponentName';

const meta = {
  title: 'Category/ComponentName',
  component: ComponentName,
  decorators: [withProviders],
} satisfies Meta<typeof ComponentName>;

export const Default: Story = {
  args: { /* props */ },
};
```

### Chromatic Integration

```typescript
// .storybook/chromatic.config.ts
export default defineConfig({
  projectToken: process.env.CHROMATIC_PROJECT_TOKEN,
  viewports: [320, 768, 1024, 1440],
  diffThreshold: 0.1,
});
```

### Running Visual Tests

```bash
# Local development
npm run storybook

# Chromatic deployment
npm run chromatic
```

## Testing Strategy

### When to Use Each Tool

| Scenario | Unit Test | Integration Test | E2E Test | Visual Test |
|----------|-----------|------------------|----------|-------------|
| Component logic | ✅ | | | |
| API endpoints | | ✅ | | |
| User workflows | | | ✅ | |
| UI appearance | | | | ✅ |
| Database operations | | ✅ | | |
| Authentication | | ✅ | ✅ | |

### Test Data

- **Mock Data**: Use for isolated component testing
- **Test Fixtures**: Predefined data for integration tests
- **Dynamic Data**: Generate fresh data for E2E tests
- **Seed Data**: Use existing seeded data when possible

### CI/CD Integration

Tests run in parallel with different configurations:

1. **Unit/Integration**: Fast feedback on code changes
2. **E2E**: Full browser testing on merged PRs
3. **Visual**: UI regression on component changes
4. **Performance**: Load testing on releases

### Performance Considerations

- **Parallel Execution**: Tests run in parallel for speed
- **Shared State**: Use auth state persistence to avoid repeated logins
- **Selective Testing**: Only run affected tests on changes
- **Caching**: Cache dependencies and browser binaries

## Troubleshooting

### Common Issues

1. **Flaky Tests**: Use proper waits and stable selectors
2. **Auth Failures**: Check environment variables and auth flow
3. **Timeout Errors**: Increase timeouts for slow operations
4. **Visual Diffs**: Review Chromatic diffs carefully

### Debug Commands

```bash
# Run tests with detailed output
npx playwright test --reporter=line

# Run specific browser
npx playwright test --project=chromium

# Generate trace files
npx playwright test --trace=on
```

