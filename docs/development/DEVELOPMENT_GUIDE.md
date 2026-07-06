# LaborForge Development Guide

## Overview

This guide provides comprehensive instructions for setting up, developing, and contributing to the LaborForge platform.

## Quick Start

### Prerequisites
- **Docker & Docker Compose**: For containerized development
- **Python 3.11+**: Backend development
- **Node.js 18+**: Frontend development
- **Git**: Version control
- **PostgreSQL**: Database (included in Docker)

### Initial Setup
```bash
# Clone repository
git clone <repository-url>
cd laborforge

# Start development environment
docker-compose -f docker/docker-compose.yml up -d

# Wait for services to be ready
sleep 30

# Run database migrations
docker-compose -f docker/docker-compose.yml exec api alembic upgrade head

# Seed database
docker-compose -f docker/docker-compose.yml exec api python -m modules.seed_complete_database

# Access the application
# Frontend: http://localhost
# API: http://localhost:8080
```

## Docker Environment & Architecture

### Docker Setup Overview
LaborForge uses a multi-container Docker setup with the following key characteristics:

#### Container Architecture
```
laborforge/
├── docker/
│   ├── docker-compose.yml          # Main development compose file
│   ├── docker-compose.dev.yml      # Development-specific overrides
│   ├── docker-compose.optimized.yml # Performance-optimized version
│   ├── docker-compose.safe-optimized.yml # Safe performance version
│   ├── Dockerfile                  # Backend API container
│   ├── Dockerfile.frontend         # Frontend container
│   ├── Dockerfile.optimized        # Optimized backend
│   ├── Dockerfile.frontend.optimized # Optimized frontend
│   ├── nginx.conf                  # Nginx configuration
│   ├── nginx.optimized.conf        # Optimized nginx config
│   ├── nginx.safe-optimized.conf   # Safe optimized nginx
│   ├── postgresql.conf             # PostgreSQL configuration
│   └── requirements.txt            # Python dependencies
```

#### Key Services
- **API Container**: FastAPI backend with Python 3.11+
- **Frontend Container**: React/TypeScript with Vite
- **PostgreSQL**: Primary database with custom configuration
- **Nginx**: Reverse proxy and static file serving
- **Redis**: Caching and session storage (optional)

#### Docker Compose Variants
```bash
# Standard development setup
docker-compose -f docker/docker-compose.yml up -d

# Development with overrides
docker-compose -f docker/docker-compose.yml -f docker/docker-compose.dev.yml up -d

# Performance optimized
docker-compose -f docker/docker-compose.optimized.yml up -d

# Safe performance (recommended for production-like testing)
docker-compose -f docker/docker-compose.safe-optimized.yml up -d
```

#### Container Build Process
```bash
# Build all services
docker-compose -f docker/docker-compose.yml build

# Build specific service
docker-compose -f docker/docker-compose.yml build api
docker-compose -f docker/docker-compose.yml build frontend

# Build with no cache (for dependency updates)
docker-compose -f docker/docker-compose.yml build --no-cache api

# Build optimized versions
docker-compose -f docker/docker-compose.optimized.yml build
```

### Database Architecture & Management

#### Migration Strategy
LaborForge uses **proper Alembic migration chains** for database schema management:

- **Create new migrations** for schema changes using `alembic revision -m "description"`
- **Migration chain integrity** is critical - ensure proper revision linking
- **Complete database reset** is available for development convenience but not required
- **Alembic migrations** support both development and production deployments
- **Never edit existing migrations** that have been merged - create new ones instead

#### Creating Database Migrations

```bash
# Create a new migration (auto-generate from model changes)
alembic revision --autogenerate -m "add user preferences table"

# Create a blank migration (for data migrations or complex changes)
alembic revision -m "migrate legacy data format"

# Apply migrations
alembic upgrade head

# Rollback one migration
alembic downgrade -1

# Check current migration status
alembic current

# View migration history
alembic history
```

**Best Practices:**
1. **Review auto-generated migrations** - Alembic may miss custom constraints or complex changes
2. **Test migrations** in both directions (upgrade and downgrade)
3. **Keep migrations atomic** - one logical change per migration
4. **Document complex migrations** with comments explaining the reasoning
5. **Never modify merged migrations** - always create new migrations for changes

#### Database Reset & Seeding Process
The canonical reset path is the Go CLI. The legacy Python installer reset path
is deprecated and should not be used for launch rehearsals.

```bash
# From host (NOT inside container)
lf reset --yes
```

**Why from host?** The reset system executes Docker commands and manages the entire environment.
For the full launch rehearsal sequence, including local coding agent bootstrap,
no-LLM smoke, platform-debug checks, and production promotion gates, see
`docs/development/LAUNCH_READINESS_CHECKLIST.md`.

#### Reset System Capabilities
```bash
# Reset with the default dev profile
lf reset --yes

# Inspect reset options
lf reset --help
```

#### Seeding Process
The seeding system populates the database with:

1. **Ecosystems**: Admin, LaborForge, and custom ecosystems
2. **Users**: Superusers, admins, and regular users
3. **Agents**: Pre-configured AI agents with different capabilities
4. **Tools**: Tool registry and ecosystem-specific tool configurations
5. **API Keys**: Provider integrations and ecosystem-specific keys
6. **Cascading Configuration**: Hierarchical settings inheritance
7. **Vector DB Providers**: Embedding and search infrastructure

#### Seeding Data Sources
```
imports/
├── admin/                    # System-level data
│   ├── agents.csv           # System agents (Admin Agent, Orchestrator, etc.)
│   ├── ecosystem.csv        # Admin ecosystem
│   ├── ecosystem_tools.csv  # System tool configurations
│   └── users.csv            # Superuser accounts
├── laborforge/              # Main ecosystem data
│   ├── agents.csv           # LaborForge-specific agents
│   ├── ecosystem.csv        # LaborForge ecosystem
│   └── users.csv            # Ecosystem users
├── sonder-uncertainly/      # Example ecosystem
├── hipster-energy-club/     # Example ecosystem
└── test_data/               # Analytics and testing data
```

#### Database Connection Management
```python
# Database URL patterns
DATABASE_URL = "postgresql://user:password@localhost:5432/laborforge"

# Connection pooling configuration
engine = create_engine(
    DATABASE_URL,
    pool_size=20,
    max_overflow=30,
    pool_pre_ping=True,
    pool_recycle=3600
)

# Session management
def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
```

### Environment Configuration

#### Configuration Hierarchy
LaborForge uses a cascading configuration system:

1. **Environment Variables** (highest priority)
2. **config/settings.yaml** (base configuration)
3. **Ecosystem-specific overrides** (per-ecosystem settings)
4. **Default values** (lowest priority)

#### Key Environment Variables
```bash
# Database
DATABASE_URL="postgresql://user:password@localhost:5432/laborforge"

# Security
SECRET_KEY="your-secret-key"
JWT_ALGORITHM="HS256"
ACCESS_TOKEN_EXPIRE_MINUTES=30

# Testing
TEST_MODE=true  # Enables stubbed behavior for offline testing

# API Keys (optional, can be configured via UI)
OPENAI_API_KEY="your-openai-key"
ANTHROPIC_API_KEY="your-anthropic-key"
GOOGLE_API_KEY="your-google-key"
GEMINI_API_KEY="your-gemini-key"
OPENROUTER_API_KEY="your-openrouter-key"
HUGGINGFACE_API_KEY="your-huggingface-key"
OLLAMA_API_KEY="your-ollama-key"
TAVILY_API_KEY="your-tavily-key"
```

#### API Key Management
API keys are managed through multiple layers:

1. **config/api_keys.yaml**: Global and ecosystem-specific keys
2. **Database storage**: Encrypted storage in ecosystem_api_keys table
3. **UI configuration**: Settings page for key management
4. **Environment variables**: For development and CI/CD

```yaml
# config/api_keys.yaml structure
global:
  openai: "your-openai-key"
  anthropic: "your-anthropic-key"
  google: "your-google-key"
  gemini: "your-gemini-key"
  openrouter: "your-openrouter-key"
  huggingface: "your-huggingface-key"
  ollama: "your-ollama-key"
  tavily: "your-tavily-key"

ecosystems:
  admin:
    openai: "admin-openai-key"
    anthropic: "admin-anthropic-key"
  laborforge:
    openai: "laborforge-openai-key"
    gemini: "laborforge-gemini-key"
```

### Development Workflow

#### Code Modification Process
When modifying the application:

1. **Schema Changes**: Update models in `modules/models.py`
2. **Database Reset**: Run `python -m installer reset` to apply changes
3. **Data Seeding**: Ensure new data is included in import CSV files
4. **API Updates**: Modify endpoints in `modules/api/`
5. **Frontend Updates**: Update React components in `frontend/src/`
6. **Testing**: Run tests to verify changes

#### Testing Integration
The testing system integrates with the development workflow:

```bash
# Run tests in container
docker exec -w /app laborforge_api pytest -q

# Run specific test suites
docker exec -w /app laborforge_api pytest -q -m conversations
docker exec -w /app laborforge_api pytest -q -m streaming
docker exec -w /app laborforge_api pytest -q -m tools

# Test with real providers (requires API keys)
docker exec -w /app laborforge_api TEST_MODE=false pytest -q
```

#### Frontend Development
```bash
# Start frontend development server
cd frontend
npm run dev

# Build for production
npm run build

# Run frontend tests
npm test
npm run test:e2e
```

#### Backend Development
```bash
# Run backend in development mode
docker exec -w /app laborforge_api uvicorn runtime.api:app --reload --host 0.0.0.0 --port 8000

# Run specific modules
docker exec -w /app laborforge_api python -c "from modules.seed_complete_database import seed_complete_database; seed_complete_database()"

# Debug specific functionality
docker exec -w /app laborforge_api python -c "from modules.database import SessionLocal; from modules.models import User; db = SessionLocal(); users = db.query(User).all(); print(f'Found {len(users)} users'); db.close()"
```

### Performance & Optimization

#### Docker Performance Tuning
```bash
# Use optimized compose file
docker-compose -f docker/docker-compose.optimized.yml up -d

# Monitor container performance
docker stats

# Optimize build process
docker-compose -f docker/docker-compose.optimized.yml build --parallel
```

#### Database Performance
```python
# Connection pooling
engine = create_engine(
    DATABASE_URL,
    pool_size=20,
    max_overflow=30,
    pool_pre_ping=True,
    pool_recycle=3600
)

# Query optimization
def get_agents_optimized(ecosystem_id: int, db: Session) -> List[Agent]:
    return db.query(Agent).filter(
        Agent.ecosystem_id == ecosystem_id,
        Agent.is_active == True
    ).options(
        joinedload(Agent.ecosystem),
        joinedload(Agent.conversations)
    ).all()
```

#### Frontend Performance
```typescript
// Code splitting
const DashboardPage = lazy(() => import('./pages/DashboardPage'));

// Bundle optimization
export default defineConfig({
  build: {
    rollupOptions: {
      output: {
        manualChunks: {
          vendor: ['react', 'react-dom'],
          mui: ['@mui/material', '@mui/icons-material'],
        },
      },
    },
  },
});
```

### Troubleshooting & Debugging

#### Common Docker Issues
```bash
# Container won't start
docker-compose -f docker/docker-compose.yml logs api

# Database connection issues
docker exec -w /app laborforge_api python -c "from modules.database import SessionLocal; db = SessionLocal(); result = db.execute('SELECT 1'); print('DB OK' if result else 'DB Error'); db.close()"

# Reset everything
docker-compose -f docker/docker-compose.yml down -v
python scripts/complete_reset_optimized.py --test-data --optimize
```

#### Database Issues
```bash
# Check database status
docker exec -w /app laborforge_postgres psql -U user -d laborforge -c "SELECT version();"

# Reset database
python scripts/complete_reset_optimized.py --test-data --optimize

# Check specific tables
docker exec -w /app laborforge_api python -c "from modules.database import SessionLocal; from modules.models import Ecosystem; db = SessionLocal(); ecosystems = db.query(Ecosystem).all(); print(f'Ecosystems: {[e.name for e in ecosystems]}'); db.close()"
```

#### API Issues
```bash
# Check API health
curl http://localhost:8000/health

# Check API logs
docker-compose -f docker/docker-compose.yml logs api

# Test specific endpoint
curl -H "Authorization: Bearer YOUR_TOKEN" http://localhost:8000/api/ecosystems
```

#### Frontend Issues
```bash
# Check frontend build
cd frontend
npm run build

# Check for TypeScript errors
npm run type-check

# Clear cache and rebuild
rm -rf node_modules package-lock.json
npm install
npm run build
```

## Development Environment

### Backend Development

#### Local Python Setup
```bash
# Create virtual environment
python -m venv .venv
source .venv/bin/activate  # On Windows: .venv\Scripts\activate

# Install dependencies
pip install poetry
poetry install

# Set environment variables
export DATABASE_URL="postgresql://user:password@localhost:5432/laborforge"
export SECRET_KEY="your-secret-key"
export OPENAI_API_KEY="your-openai-key"

# Run development server
uvicorn runtime.api:app --reload --host 0.0.0.0 --port 8000
```

#### Backend Project Structure
```
modules/
├── api/                    # API endpoints
│   ├── auth.py            # Authentication
│   ├── agents.py          # Agent management
│   ├── conversations.py   # Chat conversations
│   ├── analytics.py       # Analytics
│   └── admin.py           # Admin functions
├── providers/             # AI provider integrations
│   ├── openai.py         # OpenAI integration
│   ├── anthropic.py      # Anthropic integration
│   └── gemini.py         # Google Gemini integration
├── models.py              # Database models
├── database.py            # Database connection
├── analytics_collector.py # Analytics collection
├── cost_tracker.py        # Cost tracking
├── system_monitoring.py   # System monitoring
└── scheduler.py           # Task scheduling
```

#### Backend Development Workflow
```bash
# Run tests
pytest tests/ -v

# Run specific test file
pytest tests/test_agents.py -v

# Run with coverage
pytest tests/ --cov=modules --cov-report=html

# Lint code
flake8 modules/
black modules/
isort modules/

# Type checking
mypy modules/

# Database migrations
alembic revision --autogenerate -m "Add new table"
alembic upgrade head
```

### Frontend Development

#### Local Node.js Setup
```bash
# Navigate to frontend directory
cd frontend

# Install dependencies
npm install

# Set environment variables
export VITE_API_URL="http://localhost:8080"
export VITE_ENVIRONMENT="development"

# Run development server
npm run dev
```

#### Frontend Project Structure
```
frontend/src/
├── api/                   # API client
│   ├── index.ts          # Main API client
│   └── content.ts        # Content API
├── components/            # Reusable components
│   ├── ChatWindow.tsx    # Chat interface
│   ├── Dashboard.tsx     # Analytics dashboard
│   └── AgentForm.tsx     # Agent management
├── pages/                # Page components
│   ├── DashboardPage.tsx # Main dashboard
│   ├── ChatPage.tsx      # Chat interface
│   └── AgentsPage.tsx    # Agent management
├── types/                # TypeScript types
├── utils/                # Utility functions
└── constants/            # Application constants
```

#### Frontend Development Workflow
```bash
# Run tests
npm test

# Run tests with coverage
npm test -- --coverage

# Run E2E tests
npm run test:e2e

# Lint code
npm run lint

# Format code
npm run format

# Type checking
npm run type-check

# Build for production
npm run build
```

## Coding Standards

### Python Backend Standards

#### Code Style
```python
# Use type hints
from typing import List, Dict, Optional, Any

def create_agent(
    name: str,
    model: str,
    provider: str,
    ecosystem_id: int,
    description: Optional[str] = None
) -> Agent:
    """Create a new AI agent.
    
    Args:
        name: Agent name
        model: AI model to use
        provider: AI provider
        ecosystem_id: Ecosystem ID
        description: Optional description
        
    Returns:
        Created agent instance
        
    Raises:
        ValueError: If required fields are missing
    """
    if not name or not model or not provider:
        raise ValueError("Name, model, and provider are required")
    
    agent = Agent(
        name=name,
        model=model,
        provider=provider,
        ecosystem_id=ecosystem_id,
        description=description
    )
    
    return agent

# Use dataclasses for data structures
from dataclasses import dataclass
from datetime import datetime

@dataclass
class AgentConfig:
    name: str
    model: str
    provider: str
    system_prompt: Optional[str] = None
    is_active: bool = True
    created_at: datetime = field(default_factory=datetime.utcnow)
```

#### Error Handling
```python
import logging
from typing import Optional

logger = logging.getLogger(__name__)

class AgentError(Exception):
    """Base exception for agent-related errors."""
    pass

class AgentNotFoundError(AgentError):
    """Raised when agent is not found."""
    pass

class AgentCreationError(AgentError):
    """Raised when agent creation fails."""
    pass

def get_agent(agent_id: int, db: Session) -> Optional[Agent]:
    """Get agent by ID with proper error handling."""
    try:
        agent = db.query(Agent).filter(Agent.id == agent_id).first()
        if not agent:
            raise AgentNotFoundError(f"Agent {agent_id} not found")
        return agent
    except Exception as e:
        logger.error(f"Error getting agent {agent_id}: {e}")
        raise AgentError(f"Failed to get agent: {e}")

def create_agent_safe(agent_data: Dict[str, Any], db: Session) -> Agent:
    """Create agent with comprehensive error handling."""
    try:
        # Validate input data
        required_fields = ["name", "model", "provider", "ecosystem_id"]
        for field in required_fields:
            if field not in agent_data:
                raise ValueError(f"Missing required field: {field}")
        
        # Create agent
        agent = Agent(**agent_data)
        db.add(agent)
        db.commit()
        db.refresh(agent)
        
        logger.info(f"Created agent: {agent.name} (ID: {agent.id})")
        return agent
        
    except ValueError as e:
        logger.error(f"Validation error: {e}")
        raise AgentCreationError(f"Invalid agent data: {e}")
    except Exception as e:
        logger.error(f"Database error: {e}")
        db.rollback()
        raise AgentCreationError(f"Failed to create agent: {e}")
```

#### Testing Standards
```python
import pytest
from unittest.mock import Mock, patch
from fastapi.testclient import TestClient

class TestAgentManagement:
    """Test suite for agent management functionality."""
    
    def test_create_agent_success(self, client: TestClient, test_user, test_ecosystem):
        """Test successful agent creation."""
        # Arrange
        agent_data = {
            "name": "Test Agent",
            "model": "gpt-4",
            "provider": "openai",
            "system_prompt": "You are a helpful assistant."
        }
        
        # Act
        response = client.post(
            "/api/agents",
            json=agent_data,
            headers=self._get_auth_headers(test_user)
        )
        
        # Assert
        assert response.status_code == 201
        data = response.json()
        assert data["name"] == agent_data["name"]
        assert data["model"] == agent_data["model"]
        assert data["provider"] == agent_data["provider"]
    
    def test_create_agent_missing_fields(self, client: TestClient, test_user):
        """Test agent creation with missing required fields."""
        # Arrange
        agent_data = {
            "name": "Test Agent"
            # Missing model and provider
        }
        
        # Act
        response = client.post(
            "/api/agents",
            json=agent_data,
            headers=self._get_auth_headers(test_user)
        )
        
        # Assert
        assert response.status_code == 422
    
    @patch('modules.providers.openai.OpenAIProvider.generate_response')
    def test_agent_chat_response(self, mock_generate, client: TestClient, test_user):
        """Test agent chat response generation."""
        # Arrange
        mock_generate.return_value = {
            "content": "Hello! How can I help you?",
            "tokens_used": 10,
            "cost": 0.002
        }
        
        # Act
        response = client.post(
            "/api/conversations/1/messages",
            json={"content": "Hello", "sender": "user"},
            headers=self._get_auth_headers(test_user)
        )
        
        # Assert
        assert response.status_code == 201
        mock_generate.assert_called_once()
    
    def _get_auth_headers(self, user):
        """Helper method to get authentication headers."""
        return {
            "Authorization": f"Bearer {user.access_token}",
            "X-Ecosystem-ID": str(user.ecosystem_id)
        }
```

### TypeScript Frontend Standards

#### Code Style
```typescript
// Use TypeScript interfaces for type safety
interface Agent {
  id: number;
  name: string;
  description?: string;
  model: string;
  provider: string;
  system_prompt?: string;
  is_active: boolean;
  ecosystem_id: number;
  created_at: string;
  updated_at: string;
}

interface CreateAgentRequest {
  name: string;
  description?: string;
  model: string;
  provider: string;
  system_prompt?: string;
  is_active?: boolean;
}

// Use React hooks properly
import { useState, useEffect, useCallback, useMemo } from 'react';

const useAgents = () => {
  const [agents, setAgents] = useState<Agent[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const fetchAgents = useCallback(async () => {
    try {
      setLoading(true);
      setError(null);
      const response = await getAgents();
      setAgents(response);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to fetch agents');
    } finally {
      setLoading(false);
    }
  }, []);

  const createAgent = useCallback(async (agentData: CreateAgentRequest) => {
    try {
      setLoading(true);
      setError(null);
      const newAgent = await createAgentAPI(agentData);
      setAgents(prev => [...prev, newAgent]);
      return newAgent;
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to create agent');
      throw err;
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    fetchAgents();
  }, [fetchAgents]);

  return {
    agents,
    loading,
    error,
    fetchAgents,
    createAgent,
  };
};

// Use proper error boundaries
class ErrorBoundary extends React.Component<
  { children: React.ReactNode },
  { hasError: boolean; error?: Error }
> {
  constructor(props: { children: React.ReactNode }) {
    super(props);
    this.state = { hasError: false };
  }

  static getDerivedStateFromError(error: Error) {
    return { hasError: true, error };
  }

  componentDidCatch(error: Error, errorInfo: React.ErrorInfo) {
    console.error('Error caught by boundary:', error, errorInfo);
    // Log to monitoring service
  }

  render() {
    if (this.state.hasError) {
      return (
        <Box sx={{ p: 3, textAlign: 'center' }}>
          <Typography variant="h5" color="error" gutterBottom>
            Something went wrong
          </Typography>
          <Button
            variant="contained"
            onClick={() => window.location.reload()}
            sx={{ mt: 2 }}
          >
            Reload Page
          </Button>
        </Box>
      );
    }

    return this.props.children;
  }
}
```

#### Component Standards
```typescript
// Use proper prop types and default values
interface ChatWindowProps {
  conversationId?: number;
  agentId?: number;
  chatMode: 'agent' | 'conversation';
  onMessageSent?: (message: Message) => void;
  className?: string;
}

const ChatWindow: React.FC<ChatWindowProps> = ({
  conversationId,
  agentId,
  chatMode,
  onMessageSent,
  className,
}) => {
  // Component implementation
  return (
    <Box className={className} sx={{ height: '100%', display: 'flex', flexDirection: 'column' }}>
      {/* Component content */}
    </Box>
  );
};

// Use custom hooks for reusable logic
const useChat = (conversationId?: number) => {
  const [messages, setMessages] = useState<Message[]>([]);
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const sendMessage = useCallback(async (content: string) => {
    if (!conversationId) return;

    try {
      setIsLoading(true);
      setError(null);
      
      const message = await sendMessageAPI(conversationId, content);
      setMessages(prev => [...prev, message]);
      
      return message;
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to send message');
      throw err;
    } finally {
      setIsLoading(false);
    }
  }, [conversationId]);

  const loadMessages = useCallback(async () => {
    if (!conversationId) return;

    try {
      setIsLoading(true);
      setError(null);
      
      const response = await getMessages(conversationId);
      setMessages(response.messages);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load messages');
    } finally {
      setIsLoading(false);
    }
  }, [conversationId]);

  useEffect(() => {
    loadMessages();
  }, [loadMessages]);

  return {
    messages,
    isLoading,
    error,
    sendMessage,
    loadMessages,
  };
};
```

## Debugging Guide

### Backend Debugging

#### Logging Configuration
```python
import logging
import sys
from typing import Any, Dict

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler('logs/app.log')
    ]
)

logger = logging.getLogger(__name__)

# Use structured logging
def log_api_request(request: Any, response: Any, duration: float) -> None:
    """Log API request details."""
    logger.info(
        "API Request",
        extra={
            "method": request.method,
            "path": request.url.path,
            "status_code": response.status_code,
            "duration": duration,
            "user_id": getattr(request.state, 'user_id', None),
            "ecosystem_id": request.headers.get('X-Ecosystem-ID'),
        }
    )

# Debug specific modules
def debug_agent_creation(agent_data: Dict[str, Any]) -> None:
    """Debug agent creation process."""
    logger.debug(f"Creating agent with data: {agent_data}")
    
    # Validate data
    required_fields = ["name", "model", "provider", "ecosystem_id"]
    for field in required_fields:
        if field not in agent_data:
            logger.error(f"Missing required field: {field}")
            raise ValueError(f"Missing required field: {field}")
    
    logger.debug("Agent data validation passed")
```

#### Database Debugging
```python
from sqlalchemy import event
from sqlalchemy.orm import Session

# Enable SQL query logging
@event.listens_for(Session, "after_cursor_execute")
def receive_after_cursor_execute(conn, cursor, statement, parameters, context, executemany):
    """Log all SQL queries for debugging."""
    logger.debug(f"SQL Query: {statement}")
    logger.debug(f"Parameters: {parameters}")

# Debug database connections
def debug_database_connection(db: Session) -> None:
    """Debug database connection and performance."""
    try:
        # Test connection
        result = db.execute("SELECT 1")
        logger.debug("Database connection successful")
        
        # Check connection pool
        pool = db.bind.pool
        logger.debug(f"Connection pool size: {pool.size()}")
        logger.debug(f"Checked out connections: {pool.checkedout()}")
        
    except Exception as e:
        logger.error(f"Database connection error: {e}")
        raise
```

#### API Debugging
```python
from fastapi import Request, Response
import time

@app.middleware("http")
async def debug_middleware(request: Request, call_next):
    """Debug middleware for API requests."""
    start_time = time.time()
    
    # Log request
    logger.debug(f"Request: {request.method} {request.url.path}")
    logger.debug(f"Headers: {dict(request.headers)}")
    
    # Process request
    response = await call_next(request)
    
    # Log response
    duration = time.time() - start_time
    logger.debug(f"Response: {response.status_code} in {duration:.2f}s")
    
    return response

# Debug specific endpoints
@app.get("/debug/agents")
async def debug_agents(db: Session = Depends(get_db)):
    """Debug endpoint for agent data."""
    try:
        agents = db.query(Agent).all()
        logger.debug(f"Found {len(agents)} agents")
        
        for agent in agents:
            logger.debug(f"Agent: {agent.name} (ID: {agent.id})")
        
        return {"agents": [agent.to_dict() for agent in agents]}
        
    except Exception as e:
        logger.error(f"Error in debug_agents: {e}")
        raise HTTPException(status_code=500, detail=str(e))
```

### Frontend Debugging

#### React DevTools
```typescript
// Enable React DevTools in development
if (process.env.NODE_ENV === 'development') {
  const { worker } = require('./mocks/browser');
  worker.start();
}

// Use React DevTools profiler
import { Profiler } from 'react';

const ProfilerWrapper: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const handleProfiler = (id: string, phase: string, actualDuration: number) => {
    console.log(`Component ${id} took ${actualDuration}ms to ${phase}`);
  };

  return (
    <Profiler id="App" onRender={handleProfiler}>
      {children}
    </Profiler>
  );
};
```

#### Debug Hooks
```typescript
// Custom debug hook
const useDebug = (componentName: string) => {
  const debug = useCallback((message: string, data?: any) => {
    if (process.env.NODE_ENV === 'development') {
      console.log(`[${componentName}] ${message}`, data);
    }
  }, [componentName]);

  return debug;
};

// Use in components
const ChatWindow: React.FC<ChatWindowProps> = (props) => {
  const debug = useDebug('ChatWindow');
  
  useEffect(() => {
    debug('Component mounted', props);
  }, [debug, props]);
  
  const handleSendMessage = useCallback(async (content: string) => {
    debug('Sending message', { content, conversationId: props.conversationId });
    
    try {
      const message = await sendMessageAPI(props.conversationId!, content);
      debug('Message sent successfully', message);
      return message;
    } catch (error) {
      debug('Message send failed', error);
      throw error;
    }
  }, [debug, props.conversationId]);
  
  // Component implementation
};
```

#### Network Debugging
```typescript
// Axios interceptor for debugging
api.interceptors.request.use(
  (config) => {
    if (process.env.NODE_ENV === 'development') {
      console.log('API Request:', {
        method: config.method,
        url: config.url,
        data: config.data,
        headers: config.headers,
      });
    }
    return config;
  },
  (error) => {
    console.error('API Request Error:', error);
    return Promise.reject(error);
  }
);

api.interceptors.response.use(
  (response) => {
    if (process.env.NODE_ENV === 'development') {
      console.log('API Response:', {
        status: response.status,
        data: response.data,
        headers: response.headers,
      });
    }
    return response;
  },
  (error) => {
    console.error('API Response Error:', {
      status: error.response?.status,
      data: error.response?.data,
      message: error.message,
    });
    return Promise.reject(error);
  }
);
```

## Performance Optimization

### Backend Performance

#### Database Optimization
```python
# Use database indexes
from sqlalchemy import Index

class Agent(Base):
    __tablename__ = "agents"
    
    id = Column(Integer, primary_key=True, index=True)
    name = Column(String, index=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id"), index=True)
    is_active = Column(Boolean, default=True, index=True)
    
    # Composite index for common queries
    __table_args__ = (
        Index('idx_agent_ecosystem_active', 'ecosystem_id', 'is_active'),
    )

# Optimize queries
def get_active_agents_optimized(ecosystem_id: int, db: Session) -> List[Agent]:
    """Optimized query for active agents."""
    return db.query(Agent).filter(
        Agent.ecosystem_id == ecosystem_id,
        Agent.is_active == True
    ).options(
        # Eager load relationships
        joinedload(Agent.ecosystem),
        joinedload(Agent.conversations)
    ).all()

# Use connection pooling
from sqlalchemy import create_engine

engine = create_engine(
    DATABASE_URL,
    pool_size=20,
    max_overflow=30,
    pool_pre_ping=True,
    pool_recycle=3600
)
```

#### Caching Strategy
```python
import redis
from functools import wraps
import json

redis_client = redis.Redis(host='localhost', port=6379, db=0)

def cache_result(expire_time: int = 300):
    """Decorator for caching function results."""
    def decorator(func):
        @wraps(func)
        def wrapper(*args, **kwargs):
            # Create cache key
            cache_key = f"{func.__name__}:{hash(str(args) + str(kwargs))}"
            
            # Try to get from cache
            cached_result = redis_client.get(cache_key)
            if cached_result:
                return json.loads(cached_result)
            
            # Execute function
            result = func(*args, **kwargs)
            
            # Store in cache
            redis_client.setex(
                cache_key,
                expire_time,
                json.dumps(result)
            )
            
            return result
        return wrapper
    return decorator

@cache_result(expire_time=600)
def get_platform_stats(db: Session) -> Dict[str, Any]:
    """Get platform statistics with caching."""
    # Expensive calculation
    stats = calculate_platform_stats(db)
    return stats
```

### Frontend Performance

#### React Optimization
```typescript
// Use React.memo for expensive components
const MessageList = React.memo<{ messages: Message[] }>(({ messages }) => {
  const sortedMessages = useMemo(() => {
    return messages.sort((a, b) => 
      new Date(a.created_at).getTime() - new Date(b.created_at).getTime()
    );
  }, [messages]);

  return (
    <Box sx={{ flexGrow: 1, overflow: 'auto' }}>
      {sortedMessages.map((message) => (
        <MessageItem key={message.id} message={message} />
      ))}
    </Box>
  );
});

// Use useCallback for event handlers
const ChatWindow: React.FC<ChatWindowProps> = ({ conversationId }) => {
  const [messages, setMessages] = useState<Message[]>([]);
  const [isLoading, setIsLoading] = useState(false);

  const handleSendMessage = useCallback(async (content: string) => {
    if (!conversationId) return;

    setIsLoading(true);
    try {
      const message = await sendMessageAPI(conversationId, content);
      setMessages(prev => [...prev, message]);
    } catch (error) {
      console.error('Failed to send message:', error);
    } finally {
      setIsLoading(false);
    }
  }, [conversationId]);

  const handleLoadMessages = useCallback(async () => {
    if (!conversationId) return;

    setIsLoading(true);
    try {
      const response = await getMessages(conversationId);
      setMessages(response.messages);
    } catch (error) {
      console.error('Failed to load messages:', error);
    } finally {
      setIsLoading(false);
    }
  }, [conversationId]);

  useEffect(() => {
    handleLoadMessages();
  }, [handleLoadMessages]);

  return (
    <Box sx={{ height: '100%', display: 'flex', flexDirection: 'column' }}>
      <MessageList messages={messages} />
      <MessageInput onSend={handleSendMessage} disabled={isLoading} />
    </Box>
  );
};
```

#### Bundle Optimization
```typescript
// Code splitting with React.lazy
import { lazy, Suspense } from 'react';

const DashboardPage = lazy(() => import('./pages/DashboardPage'));
const ChatPage = lazy(() => import('./pages/ChatPage'));
const AgentsPage = lazy(() => import('./pages/AgentsPage'));

const AppRoutes = () => {
  return (
    <Suspense fallback={<LoadingSpinner />}>
      <Routes>
        <Route path="/dashboard" element={<DashboardPage />} />
        <Route path="/chat" element={<ChatPage />} />
        <Route path="/agents" element={<AgentsPage />} />
      </Routes>
    </Suspense>
  );
};

// Vite configuration for bundle optimization
// vite.config.ts
export default defineConfig({
  build: {
    rollupOptions: {
      output: {
        manualChunks: {
          vendor: ['react', 'react-dom'],
          mui: ['@mui/material', '@mui/icons-material'],
          charts: ['chart.js', 'react-chartjs-2'],
        },
      },
    },
  },
});
```

## Contribution Guidelines

### Pull Request Process

#### 1. Create Feature Branch
```bash
# Create feature branch
git checkout -b feature/new-feature

# Make changes
# ... code changes ...

# Commit changes with conventional commits
git add .
git commit -m "feat: add new analytics panel"
git commit -m "fix: resolve authentication issue"
git commit -m "docs: update API documentation"
```

#### 2. Code Review Checklist
- [ ] Code follows style guidelines
- [ ] Tests are written and passing
- [ ] Documentation is updated
- [ ] No breaking changes (or documented)
- [ ] Performance impact considered
- [ ] Security implications reviewed

#### 3. Pull Request Template
```markdown
## Description
Brief description of changes

## Type of Change
- [ ] Bug fix
- [ ] New feature
- [ ] Breaking change
- [ ] Documentation update

## Testing
- [ ] Unit tests added/updated
- [ ] Integration tests added/updated
- [ ] Manual testing completed

## Checklist
- [ ] Code follows style guidelines
- [ ] Self-review completed
- [ ] Documentation updated
- [ ] No console errors
- [ ] Performance impact considered

## Screenshots (if applicable)
Add screenshots for UI changes

## Additional Notes
Any additional information
```

### Code Review Standards

#### Backend Review
```python
# Good: Clear function with type hints and documentation
def create_agent(
    name: str,
    model: str,
    provider: str,
    ecosystem_id: int,
    description: Optional[str] = None
) -> Agent:
    """Create a new AI agent.
    
    Args:
        name: Agent name
        model: AI model to use
        provider: AI provider
        ecosystem_id: Ecosystem ID
        description: Optional description
        
    Returns:
        Created agent instance
        
    Raises:
        ValueError: If required fields are missing
    """
    if not name or not model or not provider:
        raise ValueError("Name, model, and provider are required")
    
    agent = Agent(
        name=name,
        model=model,
        provider=provider,
        ecosystem_id=ecosystem_id,
        description=description
    )
    
    return agent

# Bad: Unclear function without documentation
def make_agent(n, m, p, e, d=None):
    if not n or not m or not p:
        raise ValueError("missing stuff")
    a = Agent(n, m, p, e, d)
    return a
```

#### Frontend Review
```typescript
// Good: Proper TypeScript with error handling
interface CreateAgentRequest {
  name: string;
  model: string;
  provider: string;
  ecosystem_id: number;
  description?: string;
}

const createAgent = async (data: CreateAgentRequest): Promise<Agent> => {
  try {
    const response = await api.post('/api/agents', data);
    return response.data;
  } catch (error) {
    console.error('Failed to create agent:', error);
    throw new Error('Failed to create agent');
  }
};

// Bad: No type safety or error handling
const createAgent = async (data) => {
  const response = await api.post('/api/agents', data);
  return response.data;
};
```

### Testing Requirements

#### Backend Testing
```python
# Required test coverage: 80%+
# Test all public functions
# Test error conditions
# Test edge cases

def test_create_agent_success():
    """Test successful agent creation."""
    # Arrange
    agent_data = {
        "name": "Test Agent",
        "model": "gpt-4",
        "provider": "openai",
        "ecosystem_id": 1
    }
    
    # Act
    agent = create_agent(**agent_data)
    
    # Assert
    assert agent.name == agent_data["name"]
    assert agent.model == agent_data["model"]
    assert agent.provider == agent_data["provider"]

def test_create_agent_missing_fields():
    """Test agent creation with missing fields."""
    # Act & Assert
    with pytest.raises(ValueError, match="Name, model, and provider are required"):
        create_agent(name="Test", model="", provider="", ecosystem_id=1)
```

#### Frontend Testing
```typescript
// Required test coverage: 70%+
// Test all components
// Test user interactions
// Test error states

describe('AgentForm', () => {
  it('should create agent with valid data', async () => {
    const mockSubmit = jest.fn();
    
    render(
      <TestWrapper>
        <AgentForm onSubmit={mockSubmit} onCancel={jest.fn()} />
      </TestWrapper>
    );

    fireEvent.change(screen.getByLabelText(/agent name/i), {
      target: { value: 'Test Agent' },
    });

    fireEvent.click(screen.getByText(/create agent/i));

    expect(mockSubmit).toHaveBeenCalledWith(
      expect.objectContaining({
        name: 'Test Agent',
      })
    );
  });

  it('should show error with invalid data', async () => {
    render(
      <TestWrapper>
        <AgentForm onSubmit={jest.fn()} onCancel={jest.fn()} />
      </TestWrapper>
    );

    fireEvent.click(screen.getByText(/create agent/i));

    expect(screen.getByText(/name is required/i)).toBeInTheDocument();
  });
});
```

This comprehensive development guide provides all the necessary information for developers to contribute effectively to the LaborForge platform.

## Quick Reference & Key Concepts

### Architecture Summary
- **Multi-container Docker setup** with FastAPI backend and React frontend
- **Single migration strategy** - use `complete_reset_optimized.py` for schema changes
- **Cascading configuration system** with environment variables, YAML files, and database overrides
- **Multi-ecosystem design** with role-based access control (RBAC)
- **Adaptive Agent System** with provider-aware, model-specific agent creation

### Critical Development Commands
```bash
# Start development environment
docker-compose -f docker/docker-compose.yml up -d

# Reset and reseed database (from host)
python scripts/complete_reset_optimized.py --test-data --optimize

# Run tests in container
docker exec -w /app laborforge_api pytest -q

# Build specific service
docker-compose -f docker/docker-compose.yml build api

# Access frontend
# http://laborforge.localhost:8080 (on your device)
# http://localhost:8080 (standard)
```

### Key Technical Decisions
1. **Proper migration chains** - use Alembic migrations for schema changes, create new migrations instead of editing base
2. **Docker-first development** - all development happens in containers
3. **TEST_MODE environment** - enables stubbed behavior for offline testing
4. **Single source of truth** - `/chat` endpoint handles all conversation logic
5. **Frontend integration** - testing UI integrates with existing logging system

### File Locations for Common Tasks
- **Database models**: `modules/models.py`
- **API endpoints**: `modules/api/`
- **Frontend components**: `frontend/src/components/`
- **Frontend pages**: `frontend/src/pages/`
- **Test files**: `tests/`
- **Docker configuration**: `docker/`
- **Seeding data**: `imports/`
- **Configuration**: `config/settings.yaml`, `config/api_keys.yaml`

### Testing Integration Points
- **Backend test API**: `/api/tests/catalog` (already implemented)
- **Frontend test tab**: Settings page (needs TabPanel wrapper fix)
- **Logging integration**: Existing `/logging` endpoint for test output
- **Test execution**: Planned endpoints for running tests from UI

### Common Development Patterns
1. **Schema changes**: Update models → create migration (`alembic revision --autogenerate`) → apply migration (`alembic upgrade head`) → verify seeding still works
2. **New features**: Add backend API → add frontend components → add tests → update documentation
3. **Provider integration**: Add to providers/ → update api_keys.yaml → test with real keys → document configuration
4. **Tool development**: Add to tools/ → register in tool registry → configure per ecosystem → add usage examples

This guide, combined with `TESTING_SUITE.md`, provides everything needed for another developer to understand the codebase, environment setup, and continue development work effectively. 