# LaborForge Testing and Deployment Documentation

## Overview

This document covers testing strategies, deployment procedures, and development workflows for the LaborForge platform.

## Testing Strategy

### 1. Backend Testing

#### Unit Testing with pytest
**Location**: `tests/` directory

**Test Structure**:
```
tests/
├── __init__.py
├── conftest.py              # Test configuration and fixtures
├── auth/                    # Authentication tests
│   ├── test_auth_endpoints.py
│   └── test_jwt_refresh.py
├── ecosystems/              # Ecosystem tests
│   └── test_invite_accept.py
├── tenants/                 # Multi-tenant tests
│   ├── test_rbac.py
│   └── test_tenant_admin.py
├── users/                   # User management tests
│   └── test_superuser.py
├── test_agents.py           # Agent management tests
├── test_chat.py             # Chat functionality tests
├── test_conversations.py    # Conversation tests
├── test_analytics.py        # Analytics tests
├── test_tasks.py            # Task management tests
├── test_tools.py            # Tool integration tests
└── test_health.py           # Health check tests
```

#### Test Configuration (`conftest.py`)
```python
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from modules.database import get_db
from runtime.api import app

# Test database
SQLALCHEMY_DATABASE_URL = "postgresql://test_user:test_password@localhost/test_db"

engine = create_engine(SQLALCHEMY_DATABASE_URL)
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

def override_get_db():
    try:
        db = TestingSessionLocal()
        yield db
    finally:
        db.close()

app.dependency_overrides[get_db] = override_get_db

@pytest.fixture
def client():
    return TestClient(app)

@pytest.fixture
def db_session():
    db = TestingSessionLocal()
    try:
        yield db
    finally:
        db.close()

@pytest.fixture
def test_user(db_session):
    """Create a test user."""
    user = User(
        email="test@example.com",
        username="testuser",
        hashed_password="hashed_password",
        is_active=True
    )
    db_session.add(user)
    db_session.commit()
    return user

@pytest.fixture
def test_ecosystem(db_session):
    """Create a test ecosystem."""
    ecosystem = Ecosystem(
        name="Test Ecosystem",
        slug="test-ecosystem",
        description="Test ecosystem for testing"
    )
    db_session.add(ecosystem)
    db_session.commit()
    return ecosystem
```

#### Example Test Cases

**Authentication Tests** (`tests/auth/test_auth_endpoints.py`):
```python
import pytest
from fastapi.testclient import TestClient

def test_login_success(client: TestClient):
    """Test successful login."""
    response = client.post("/api/auth/login", json={
        "email": "user@example.com",
        "password": "password123"
    })
    assert response.status_code == 200
    data = response.json()
    assert "access_token" in data
    assert "token_type" in data
    assert data["token_type"] == "bearer"

def test_login_invalid_credentials(client: TestClient):
    """Test login with invalid credentials."""
    response = client.post("/api/auth/login", json={
        "email": "user@example.com",
        "password": "wrong_password"
    })
    assert response.status_code == 401

def test_protected_endpoint_without_token(client: TestClient):
    """Test accessing protected endpoint without token."""
    response = client.get("/api/agents")
    assert response.status_code == 401

def test_protected_endpoint_with_token(client: TestClient, test_user):
    """Test accessing protected endpoint with valid token."""
    # Login to get token
    login_response = client.post("/api/auth/login", json={
        "email": "user@example.com",
        "password": "password123"
    })
    token = login_response.json()["access_token"]
    
    # Access protected endpoint
    response = client.get("/api/agents", headers={
        "Authorization": f"Bearer {token}",
        "X-Ecosystem-ID": "1"
    })
    assert response.status_code == 200
```

**Agent Management Tests** (`tests/test_agents.py`):
```python
def test_create_agent(client: TestClient, test_user, test_ecosystem):
    """Test creating a new agent."""
    # Login to get token
    login_response = client.post("/api/auth/login", json={
        "email": "user@example.com",
        "password": "password123"
    })
    token = login_response.json()["access_token"]
    
    # Create agent
    agent_data = {
        "name": "Test Agent",
        "description": "A test agent",
        "model": "gpt-4",
        "provider": "openai",
        "system_prompt": "You are a helpful assistant."
    }
    
    response = client.post("/api/agents", 
        json=agent_data,
        headers={
            "Authorization": f"Bearer {token}",
            "X-Ecosystem-ID": str(test_ecosystem.id)
        }
    )
    
    assert response.status_code == 201
    data = response.json()
    assert data["name"] == agent_data["name"]
    assert data["model"] == agent_data["model"]
    assert data["ecosystem_id"] == test_ecosystem.id

def test_list_agents(client: TestClient, test_user, test_ecosystem):
    """Test listing agents."""
    # Login to get token
    login_response = client.post("/api/auth/login", json={
        "email": "user@example.com",
        "password": "password123"
    })
    token = login_response.json()["access_token"]
    
    # List agents
    response = client.get("/api/agents", headers={
        "Authorization": f"Bearer {token}",
        "X-Ecosystem-ID": str(test_ecosystem.id)
    })
    
    assert response.status_code == 200
    data = response.json()
    assert "agents" in data
    assert isinstance(data["agents"], list)
```

**Chat Functionality Tests** (`tests/test_chat.py`):
```python
def test_create_conversation(client: TestClient, test_user, test_ecosystem):
    """Test creating a new conversation."""
    # Login to get token
    login_response = client.post("/api/auth/login", json={
        "email": "user@example.com",
        "password": "password123"
    })
    token = login_response.json()["access_token"]
    
    # Create conversation
    conversation_data = {
        "agent_id": 1,
        "title": "Test Conversation",
        "initial_message": "Hello, how can you help me?"
    }
    
    response = client.post("/api/conversations", 
        json=conversation_data,
        headers={
            "Authorization": f"Bearer {token}",
            "X-Ecosystem-ID": str(test_ecosystem.id)
        }
    )
    
    assert response.status_code == 201
    data = response.json()
    assert data["title"] == conversation_data["title"]
    assert data["agent_id"] == conversation_data["agent_id"]

def test_add_message_to_conversation(client: TestClient, test_user, test_ecosystem):
    """Test adding a message to a conversation."""
    # Login to get token
    login_response = client.post("/api/auth/login", json={
        "email": "user@example.com",
        "password": "password123"
    })
    token = login_response.json()["access_token"]
    
    # Add message
    message_data = {
        "content": "What is the weather like today?",
        "sender": "user"
    }
    
    response = client.post("/api/conversations/1/messages", 
        json=message_data,
        headers={
            "Authorization": f"Bearer {token}",
            "X-Ecosystem-ID": str(test_ecosystem.id)
        }
    )
    
    assert response.status_code == 201
    data = response.json()
    assert data["content"] == message_data["content"]
    assert data["sender"] == message_data["sender"]
```

#### Integration Testing

**API Integration Tests**:
```python
def test_full_chat_flow(client: TestClient, test_user, test_ecosystem):
    """Test complete chat flow from conversation creation to message exchange."""
    # 1. Login
    login_response = client.post("/api/auth/login", json={
        "email": "user@example.com",
        "password": "password123"
    })
    token = login_response.json()["access_token"]
    headers = {
        "Authorization": f"Bearer {token}",
        "X-Ecosystem-ID": str(test_ecosystem.id)
    }
    
    # 2. Create conversation
    conversation_response = client.post("/api/conversations", 
        json={
            "agent_id": 1,
            "title": "Test Chat Flow",
            "initial_message": "Hello"
        },
        headers=headers
    )
    assert conversation_response.status_code == 201
    conversation_id = conversation_response.json()["id"]
    
    # 3. Add message
    message_response = client.post(f"/api/conversations/{conversation_id}/messages",
        json={
            "content": "How are you?",
            "sender": "user"
        },
        headers=headers
    )
    assert message_response.status_code == 201
    
    # 4. Get conversation messages
    messages_response = client.get(f"/api/conversations/{conversation_id}/messages",
        headers=headers
    )
    assert messages_response.status_code == 200
    messages = messages_response.json()["messages"]
    assert len(messages) >= 2  # Initial message + user message
```

#### Performance Testing

**Load Testing with Locust**:
```python
# locustfile.py
from locust import HttpUser, task, between

class LaborForgeUser(HttpUser):
    wait_time = between(1, 3)
    
    def on_start(self):
        """Login at the start of each user session."""
        response = self.client.post("/api/auth/login", json={
            "email": "user@example.com",
            "password": "password123"
        })
        self.token = response.json()["access_token"]
        self.headers = {
            "Authorization": f"Bearer {self.token}",
            "X-Ecosystem-ID": "1"
        }
    
    @task(3)
    def get_agents(self):
        """Test agent listing endpoint."""
        self.client.get("/api/agents", headers=self.headers)
    
    @task(2)
    def get_conversations(self):
        """Test conversation listing endpoint."""
        self.client.get("/api/conversations", headers=self.headers)
    
    @task(1)
    def create_conversation(self):
        """Test conversation creation."""
        self.client.post("/api/conversations", 
            json={
                "agent_id": 1,
                "title": "Load Test Conversation",
                "initial_message": "Hello"
            },
            headers=self.headers
        )
    
    @task(1)
    def get_analytics(self):
        """Test analytics endpoint."""
        self.client.get("/api/analytics/platform", headers=self.headers)
```

### 2. Frontend Testing

#### Unit Testing with Vitest
**Location**: `frontend/src/__tests__/`

**Test Structure**:
```
frontend/src/__tests__/
├── components/
│   ├── ChatWindow.test.tsx
│   ├── Dashboard.test.tsx
│   ├── AgentForm.test.tsx
│   └── SystemMonitoringPanel.test.tsx
├── pages/
│   ├── DashboardPage.test.tsx
│   ├── ChatPage.test.tsx
│   └── AgentsPage.test.tsx
├── api/
│   └── index.test.ts
└── utils/
    ├── agents.test.ts
    └── dateTime.test.ts
```

**Test Configuration** (`frontend/vitest.config.ts`):
```typescript
import { defineConfig } from 'vitest/config';
import react from '@vitejs/plugin-react';
import path from 'path';

export default defineConfig({
  plugins: [react()],
  test: {
    environment: 'jsdom',
    setupFiles: ['./src/__tests__/setup.ts'],
    globals: true,
  },
  resolve: {
    alias: {
      '@': path.resolve(__dirname, './src'),
    },
  },
});
```

**Test Setup** (`frontend/src/__tests__/setup.ts`):
```typescript
import '@testing-library/jest-dom';
import { vi } from 'vitest';

// Mock localStorage
const localStorageMock = {
  getItem: vi.fn(),
  setItem: vi.fn(),
  removeItem: vi.fn(),
  clear: vi.fn(),
};
global.localStorage = localStorageMock;

// Mock window.getCurrentEcosystemId
Object.defineProperty(window, 'getCurrentEcosystemId', {
  value: vi.fn(() => '1'),
  writable: true,
});

// Mock fetch
global.fetch = vi.fn();
```

**Example Component Tests**:
```typescript
// frontend/src/__tests__/components/ChatWindow.test.tsx
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { ChatWindow } from '../../components/ChatWindow';

const TestWrapper: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const queryClient = new QueryClient({
    defaultOptions: {
      queries: { retry: false },
    },
  });

  return (
    <QueryClientProvider client={queryClient}>
      {children}
    </QueryClientProvider>
  );
};

describe('ChatWindow', () => {
  it('should render chat interface', () => {
    render(
      <TestWrapper>
        <ChatWindow conversationId={1} chatMode="conversation" />
      </TestWrapper>
    );

    expect(screen.getByRole('textbox')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /send/i })).toBeInTheDocument();
  });

  it('should send message when form is submitted', async () => {
    const mockSendMessage = vi.fn();
    
    render(
      <TestWrapper>
        <ChatWindow 
          conversationId={1} 
          chatMode="conversation"
          onMessageSent={mockSendMessage}
        />
      </TestWrapper>
    );

    const input = screen.getByRole('textbox');
    const sendButton = screen.getByRole('button', { name: /send/i });

    fireEvent.change(input, { target: { value: 'Hello, world!' } });
    fireEvent.click(sendButton);

    await waitFor(() => {
      expect(mockSendMessage).toHaveBeenCalled();
    });
  });
});
```

#### E2E Testing with Playwright
**Location**: `frontend/tests/`

**Test Structure**:
```
frontend/tests/
├── auth/
│   ├── login.spec.ts
│   └── register.spec.ts
├── chat/
│   ├── conversation.spec.ts
│   └── streaming.spec.ts
├── dashboard/
│   ├── analytics.spec.ts
│   └── system-monitoring.spec.ts
├── agents/
│   ├── create-agent.spec.ts
│   └── manage-agents.spec.ts
└── utils/
    ├── test-utils.ts
    └── fixtures.ts
```

**Playwright Configuration** (`frontend/playwright.config.ts`):
```typescript
import { defineConfig, devices } from '@playwright/test';

export default defineConfig({
  testDir: './tests',
  fullyParallel: true,
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 2 : 0,
  workers: process.env.CI ? 1 : undefined,
  reporter: 'html',
  use: {
    baseURL: 'http://localhost:3000',
    trace: 'on-first-retry',
    screenshot: 'only-on-failure',
  },
  projects: [
    {
      name: 'chromium',
      use: { ...devices['Desktop Chrome'] },
    },
    {
      name: 'firefox',
      use: { ...devices['Desktop Firefox'] },
    },
    {
      name: 'webkit',
      use: { ...devices['Desktop Safari'] },
    },
  ],
  webServer: {
    command: 'npm run dev',
    url: 'http://localhost:3000',
    reuseExistingServer: !process.env.CI,
  },
});
```

**Example E2E Tests**:
```typescript
// frontend/tests/auth/login.spec.ts
import { test, expect } from '@playwright/test';

test.describe('Authentication', () => {
  test('should login successfully with valid credentials', async ({ page }) => {
    await page.goto('/login');
    
    await page.fill('[data-testid="email-input"]', 'user@example.com');
    await page.fill('[data-testid="password-input"]', 'password123');
    await page.click('[data-testid="login-button"]');
    
    await expect(page).toHaveURL('/dashboard');
    await expect(page.locator('[data-testid="user-menu"]')).toBeVisible();
  });

  test('should show error with invalid credentials', async ({ page }) => {
    await page.goto('/login');
    
    await page.fill('[data-testid="email-input"]', 'user@example.com');
    await page.fill('[data-testid="password-input"]', 'wrong_password');
    await page.click('[data-testid="login-button"]');
    
    await expect(page.locator('[data-testid="error-message"]')).toBeVisible();
    await expect(page.locator('[data-testid="error-message"]')).toContainText('Invalid credentials');
  });
});

// frontend/tests/chat/conversation.spec.ts
test.describe('Chat Functionality', () => {
  test('should create and send messages in conversation', async ({ page }) => {
    // Login
    await page.goto('/login');
    await page.fill('[data-testid="email-input"]', 'user@example.com');
    await page.fill('[data-testid="password-input"]', 'password123');
    await page.click('[data-testid="login-button"]');
    
    // Navigate to chat
    await page.goto('/chat');
    
    // Create new conversation
    await page.click('[data-testid="new-conversation-button"]');
    await page.fill('[data-testid="conversation-title"]', 'Test Conversation');
    await page.selectOption('[data-testid="agent-select"]', '1');
    await page.click('[data-testid="create-conversation-button"]');
    
    // Send message
    await page.fill('[data-testid="message-input"]', 'Hello, how can you help me?');
    await page.click('[data-testid="send-message-button"]');
    
    // Verify message appears
    await expect(page.locator('[data-testid="message-list"]')).toContainText('Hello, how can you help me?');
  });
});
```

### 3. API Testing

#### API Test Scripts
**Location**: Root directory test files

**Example API Tests**:
```python
# test_analytics_endpoints.py
import requests
import json

BASE_URL = "http://localhost:8080"

def test_platform_analytics():
    """Test platform analytics endpoint."""
    response = requests.get(f"{BASE_URL}/api/analytics/platform")
    assert response.status_code == 200
    
    data = response.json()
    assert "total_ecosystems" in data
    assert "total_platform_users" in data
    assert "total_platform_agents" in data
    assert "total_platform_conversations" in data
    assert "total_platform_cost" in data

def test_system_monitoring():
    """Test system monitoring endpoint."""
    response = requests.get(f"{BASE_URL}/api/admin/system-monitoring")
    assert response.status_code == 200
    
    data = response.json()
    assert "data" in data
    assert "cpu" in data["data"]
    assert "memory" in data["data"]
    assert "disk" in data["data"]

if __name__ == "__main__":
    test_platform_analytics()
    test_system_monitoring()
    print("All API tests passed!")
```

## Deployment Strategy

### 1. Development Environment

#### Local Development Setup
```bash
# Clone repository
git clone <repository-url>
cd laborforge

# Install dependencies
pip install poetry
poetry install

# Install frontend dependencies
cd frontend
npm install

# Start development environment
docker-compose -f docker/docker-compose.yml up -d

# Run database migrations
docker-compose -f docker/docker-compose.yml exec api alembic upgrade head

# Seed database
docker-compose -f docker/docker-compose.yml exec api python -m modules.seed_complete_database
```

#### Development Workflow
```bash
# Start development servers
docker-compose -f docker/docker-compose.yml up -d

# View logs
docker-compose -f docker/docker-compose.yml logs -f api

# Run tests
pytest tests/
npm test  # Frontend tests

# Run linting
flake8 modules/
npm run lint  # Frontend linting

# Format code
black modules/
npm run format  # Frontend formatting
```

### 2. Staging Environment

#### Staging Configuration
```yaml
# docker-compose.staging.yml
version: '3.8'
services:
  api:
    build:
      context: ..
      dockerfile: docker/Dockerfile
    environment:
      - ENVIRONMENT=staging
      - DATABASE_URL=postgresql://user:password@postgres:5432/laborforge_staging
      - LOG_LEVEL=INFO
    volumes:
      - ../logs:/app/logs
      - ../data:/app/data

  frontend:
    build:
      context: ../frontend
      dockerfile: ../docker/Dockerfile.frontend
    environment:
      - VITE_API_URL=https://staging-api.laborforge.com
      - VITE_ENVIRONMENT=staging

  postgres:
    image: postgres:15
    environment:
      - POSTGRES_DB=laborforge_staging
      - POSTGRES_USER=user
      - POSTGRES_PASSWORD=password
    volumes:
      - postgres_staging_data:/var/lib/postgresql/data

  nginx:
    image: nginx:alpine
    ports:
      - "80:80"
    volumes:
      - ./nginx.staging.conf:/etc/nginx/nginx.conf
    depends_on:
      - api
      - frontend

volumes:
  postgres_staging_data:
```

#### Staging Deployment Script
```bash
#!/bin/bash
# deploy-staging.sh

set -e

echo "Deploying to staging environment..."

# Build images
docker-compose -f docker/docker-compose.staging.yml build

# Deploy services
docker-compose -f docker/docker-compose.staging.yml up -d

# Wait for services to be ready
echo "Waiting for services to be ready..."
sleep 30

# Run database migrations
docker-compose -f docker/docker-compose.staging.yml exec api alembic upgrade head

# Run health checks
echo "Running health checks..."
curl -f http://localhost/api/health || exit 1

echo "Staging deployment completed successfully!"
```

### 3. Production Environment

#### Production Configuration
```yaml
# docker-compose.production.yml
version: '3.8'
services:
  api:
    build:
      context: ..
      dockerfile: docker/Dockerfile
    environment:
      - ENVIRONMENT=production
      - DATABASE_URL=${DATABASE_URL}
      - SECRET_KEY=${SECRET_KEY}
      - LOG_LEVEL=WARNING
    restart: unless-stopped
    deploy:
      resources:
        limits:
          memory: 2G
          cpus: '1.0'
        reservations:
          memory: 1G
          cpus: '0.5'

  frontend:
    build:
      context: ../frontend
      dockerfile: ../docker/Dockerfile.frontend.prod
    environment:
      - VITE_API_URL=${API_URL}
      - VITE_ENVIRONMENT=production
    restart: unless-stopped

  postgres:
    image: postgres:15
    environment:
      - POSTGRES_DB=${DB_NAME}
      - POSTGRES_USER=${DB_USER}
      - POSTGRES_PASSWORD=${DB_PASSWORD}
    volumes:
      - postgres_production_data:/var/lib/postgresql/data
    restart: unless-stopped
    deploy:
      resources:
        limits:
          memory: 1G
          cpus: '0.5'

  nginx:
    image: nginx:alpine
    ports:
      - "80:80"
      - "443:443"
    volumes:
      - ./nginx.production.conf:/etc/nginx/nginx.conf
      - ./ssl:/etc/nginx/ssl
    restart: unless-stopped
    depends_on:
      - api
      - frontend

  redis:
    image: redis:alpine
    restart: unless-stopped
    volumes:
      - redis_data:/data

volumes:
  postgres_production_data:
  redis_data:
```

#### Production Deployment Script
```bash
#!/bin/bash
# deploy-production.sh

set -e

echo "Starting production deployment..."

# Load environment variables
source .env.production

# Validate environment variables
required_vars=("DATABASE_URL" "SECRET_KEY" "API_URL" "DB_NAME" "DB_USER" "DB_PASSWORD")
for var in "${required_vars[@]}"; do
    if [ -z "${!var}" ]; then
        echo "Error: $var is not set"
        exit 1
    fi
done

# Create backup
echo "Creating database backup..."
docker-compose -f docker/docker-compose.production.yml exec postgres pg_dump -U $DB_USER $DB_NAME > backup_$(date +%Y%m%d_%H%M%S).sql

# Pull latest changes
git pull origin main

# Build and deploy
echo "Building and deploying services..."
docker-compose -f docker/docker-compose.production.yml build
docker-compose -f docker/docker-compose.production.yml up -d

# Wait for services to be ready
echo "Waiting for services to be ready..."
sleep 60

# Run database migrations
echo "Running database migrations..."
docker-compose -f docker/docker-compose.production.yml exec api alembic upgrade head

# Run health checks
echo "Running health checks..."
curl -f https://api.laborforge.com/health || exit 1
curl -f https://laborforge.com/ || exit 1

# Run smoke tests
echo "Running smoke tests..."
python tests/smoke_tests.py

echo "Production deployment completed successfully!"
```

### 4. CI/CD Pipeline

#### GitHub Actions Workflow
```yaml
# .github/workflows/ci-cd.yml
name: CI/CD Pipeline

on:
  push:
    branches: [ main, develop ]
  pull_request:
    branches: [ main ]

jobs:
  test:
    runs-on: ubuntu-latest
    
    services:
      postgres:
        image: postgres:15
        env:
          POSTGRES_PASSWORD: password
          POSTGRES_DB: test_db
        options: >-
          --health-cmd pg_isready
          --health-interval 10s
          --health-timeout 5s
          --health-retries 5
        ports:
          - 5432:5432

    steps:
    - uses: actions/checkout@v3
    
    - name: Set up Python
      uses: actions/setup-python@v4
      with:
        python-version: '3.11'
    
    - name: Install Python dependencies
      run: |
        pip install poetry
        poetry install
    
    - name: Set up Node.js
      uses: actions/setup-node@v3
      with:
        node-version: '18'
        cache: 'npm'
        cache-dependency-path: frontend/package-lock.json
    
    - name: Install frontend dependencies
      run: |
        cd frontend
        npm ci
    
    - name: Run backend tests
      env:
        DATABASE_URL: postgresql://postgres:password@localhost:5432/test_db
      run: |
        pytest tests/ -v --cov=modules --cov-report=xml
    
    - name: Run frontend tests
      run: |
        cd frontend
        npm test -- --coverage
    
    - name: Run linting
      run: |
        flake8 modules/
        cd frontend && npm run lint
    
    - name: Upload coverage reports
      uses: codecov/codecov-action@v3
      with:
        file: ./coverage.xml
        flags: backend
        name: backend-coverage

  build:
    needs: test
    runs-on: ubuntu-latest
    if: github.ref == 'refs/heads/main'
    
    steps:
    - uses: actions/checkout@v3
    
    - name: Set up Docker Buildx
      uses: docker/setup-buildx-action@v2
    
    - name: Login to Docker Hub
      uses: docker/login-action@v2
      with:
        username: ${{ secrets.DOCKER_USERNAME }}
        password: ${{ secrets.DOCKER_PASSWORD }}
    
    - name: Build and push Docker images
      run: |
        docker build -t laborforge/api:latest -f docker/Dockerfile .
        docker build -t laborforge/frontend:latest -f docker/Dockerfile.frontend frontend/
        docker push laborforge/api:latest
        docker push laborforge/frontend:latest

  deploy-staging:
    needs: build
    runs-on: ubuntu-latest
    if: github.ref == 'refs/heads/develop'
    
    steps:
    - uses: actions/checkout@v3
    
    - name: Deploy to staging
      run: |
        echo "Deploying to staging..."
        # Add staging deployment commands

  deploy-production:
    needs: build
    runs-on: ubuntu-latest
    if: github.ref == 'refs/heads/main'
    environment: production
    
    steps:
    - uses: actions/checkout@v3
    
    - name: Deploy to production
      run: |
        echo "Deploying to production..."
        # Add production deployment commands
```

### 5. Monitoring and Observability

#### Application Monitoring
```python
# modules/monitoring.py
import logging
import time
from functools import wraps
from typing import Callable, Any

logger = logging.getLogger(__name__)

def monitor_performance(func: Callable) -> Callable:
    """Decorator to monitor function performance."""
    @wraps(func)
    def wrapper(*args, **kwargs) -> Any:
        start_time = time.time()
        try:
            result = func(*args, **kwargs)
            duration = time.time() - start_time
            logger.info(f"{func.__name__} completed in {duration:.2f}s")
            return result
        except Exception as e:
            duration = time.time() - start_time
            logger.error(f"{func.__name__} failed after {duration:.2f}s: {e}")
            raise
    return wrapper

def log_api_request(request, response, duration: float):
    """Log API request details."""
    logger.info(
        f"API Request: {request.method} {request.url.path} "
        f"- Status: {response.status_code} "
        f"- Duration: {duration:.2f}s"
    )
```

#### Health Checks
```python
# modules/health_checks.py
from typing import Dict, Any
from sqlalchemy.orm import Session
import psutil

def check_database_health(db: Session) -> Dict[str, Any]:
    """Check database connectivity and performance."""
    try:
        # Test database connection
        db.execute("SELECT 1")
        
        # Check database size
        result = db.execute("SELECT pg_database_size(current_database())")
        db_size = result.scalar()
        
        return {
            "status": "healthy",
            "database_size_bytes": db_size,
            "active_connections": db.execute("SELECT count(*) FROM pg_stat_activity").scalar()
        }
    except Exception as e:
        return {
            "status": "unhealthy",
            "error": str(e)
        }

def check_system_health() -> Dict[str, Any]:
    """Check system resource usage."""
    try:
        cpu_percent = psutil.cpu_percent(interval=1)
        memory = psutil.virtual_memory()
        disk = psutil.disk_usage('/')
        
        return {
            "status": "healthy",
            "cpu_percent": cpu_percent,
            "memory_percent": memory.percent,
            "disk_percent": disk.percent
        }
    except Exception as e:
        return {
            "status": "unhealthy",
            "error": str(e)
        }
```

### 6. Backup and Recovery

#### Database Backup Script
```bash
#!/bin/bash
# backup-database.sh

set -e

BACKUP_DIR="/backups"
DATE=$(date +%Y%m%d_%H%M%S)
BACKUP_FILE="laborforge_backup_$DATE.sql"

echo "Creating database backup: $BACKUP_FILE"

# Create backup
docker-compose -f docker/docker-compose.production.yml exec postgres pg_dump -U $DB_USER $DB_NAME > $BACKUP_DIR/$BACKUP_FILE

# Compress backup
gzip $BACKUP_DIR/$BACKUP_FILE

# Remove old backups (keep last 7 days)
find $BACKUP_DIR -name "laborforge_backup_*.sql.gz" -mtime +7 -delete

echo "Backup completed: $BACKUP_FILE.gz"
```

#### Database Recovery Script
```bash
#!/bin/bash
# restore-database.sh

set -e

if [ -z "$1" ]; then
    echo "Usage: $0 <backup_file>"
    exit 1
fi

BACKUP_FILE=$1

echo "Restoring database from backup: $BACKUP_FILE"

# Stop application
docker-compose -f docker/docker-compose.production.yml stop api

# Restore database
gunzip -c $BACKUP_FILE | docker-compose -f docker/docker-compose.production.yml exec -T postgres psql -U $DB_USER $DB_NAME

# Start application
docker-compose -f docker/docker-compose.production.yml start api

echo "Database restoration completed"
```

## Development Workflow

### 1. Feature Development

#### Branch Strategy
```bash
# Create feature branch
git checkout -b feature/new-analytics-panel

# Make changes
# ... code changes ...

# Commit changes
git add .
git commit -m "Add new analytics panel with real-time data"

# Push branch
git push origin feature/new-analytics-panel

# Create pull request
# ... create PR on GitHub ...
```

#### Code Review Process
1. **Self-review**: Run tests and linting
2. **Peer review**: Code review by team member
3. **Automated checks**: CI/CD pipeline validation
4. **Merge**: Merge to develop branch

### 2. Testing Strategy

#### Test-Driven Development
```python
# Example TDD workflow
def test_create_agent_with_valid_data():
    """Test creating an agent with valid data."""
    # Arrange
    agent_data = {
        "name": "Test Agent",
        "model": "gpt-4",
        "provider": "openai"
    }
    
    # Act
    agent = create_agent(agent_data)
    
    # Assert
    assert agent.name == agent_data["name"]
    assert agent.model == agent_data["model"]
    assert agent.provider == agent_data["provider"]

# Implementation
def create_agent(data: Dict[str, Any]) -> Agent:
    """Create a new agent."""
    agent = Agent(**data)
    db.add(agent)
    db.commit()
    return agent
```

#### Continuous Testing
- **Unit tests**: Run on every commit
- **Integration tests**: Run on pull requests
- **E2E tests**: Run on staging deployment
- **Performance tests**: Run weekly

### 3. Release Management

#### Version Strategy
```bash
# Semantic versioning
MAJOR.MINOR.PATCH

# Example: 1.2.3
# 1 = Major version (breaking changes)
# 2 = Minor version (new features)
# 3 = Patch version (bug fixes)
```

#### Release Process
1. **Feature freeze**: Stop new feature development
2. **Testing**: Comprehensive testing on staging
3. **Bug fixes**: Address any issues found
4. **Release notes**: Document changes
5. **Deployment**: Deploy to production
6. **Monitoring**: Monitor for issues

This comprehensive testing and deployment strategy ensures reliable, scalable, and maintainable software delivery for the LaborForge platform. 