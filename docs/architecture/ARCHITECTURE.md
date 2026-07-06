# LaborForge Architecture Documentation

## Overview

LaborForge is a multi-ecosystem AI platform built with FastAPI (backend) and React/TypeScript (frontend), designed to provide comprehensive AI agent management, conversation handling, and analytics capabilities.

## System Architecture

### Core Components

#### 1. Backend (FastAPI)
- **Location**: `modules/` and `runtime/`
- **Entry Point**: `runtime/api.py`
- **Database**: PostgreSQL with SQLAlchemy ORM
- **Authentication**: JWT-based with role-based access control
- **Key Features**:
  - Multi-ecosystem support with isolation
  - Real-time system monitoring with psutil
  - Comprehensive analytics and cost tracking
  - Task scheduling and management
  - Agent orchestration and management
  - **Cascading Configuration System**: Hierarchical settings inheritance
  - **Tool Management**: Centralized tool registry with ecosystem-specific configurations
  - **Prompt Engineering**: Dynamic prompt assembly with tool-specific prompts

#### 2. Frontend (React/TypeScript)
- **Location**: `frontend/`
- **Framework**: React with TypeScript and Material-UI
- **State Management**: React Query for server state
- **Key Features**:
  - Real-time chat interface with streaming
  - Dashboard with live analytics
  - Multi-ecosystem navigation
  - Agent management interface
  - System monitoring panels
  - **Tool Configuration UI**: Advanced JSON editor with validation
  - **System Tool Management**: Admin-only tool restrictions
  - **Settings Management**: Role-based configuration interface

#### 3. Database Layer
- **Database**: PostgreSQL
- **ORM**: SQLAlchemy
- **Migrations**: Alembic
- **Key Tables**:
  - `users`: User management with roles
  - `ecosystems`: Multi-tenant ecosystem isolation
  - `agents`: AI agent definitions and configurations
  - `conversations`: Chat conversation management
  - `messages`: Individual message storage
  - `analytics`: Platform and ecosystem analytics
  - `tasks`: Scheduled task management
  - `ecosystem_tool_configs`: Tool configurations per ecosystem
  - `ecosystem_api_keys`: API key management per ecosystem
  - `system_tools`: Global tool registry

#### 4. Containerization
- **Location**: `docker/`
- **Services**: API, Frontend, PostgreSQL, Nginx
- **Orchestration**: Docker Compose
- **Key Features**:
  - Development and production configurations
  - Volume management for data persistence
  - Reverse proxy with Nginx

## Multi-Ecosystem Architecture

### Ecosystem Isolation
- Each ecosystem has its own namespace and data isolation
- Users can belong to multiple ecosystems
- Superusers have cross-ecosystem access
- Agents are ecosystem-specific
- Analytics are tracked per ecosystem

### Authentication & Authorization
- JWT-based authentication
- Role-based access control (user, admin, superuser)
- Ecosystem membership validation
- API key management per ecosystem

### Cascading Configuration System
- **Hierarchical Settings**: System defaults → Ecosystem overrides → Agent-specific configs
- **Settings Manager**: Simplified interface for accessing cascading settings
- **Configuration Inheritance**: Automatic fallback to parent levels
- **Multi-tenant Overrides**: Ecosystem-specific prompt and tool configurations

## Key Modules

### 1. API Modules (`modules/api/`)
- `auth.py`: Authentication and authorization
- `agents.py`: Agent CRUD operations
- `conversations.py`: Chat conversation management
- `analytics.py`: Analytics and reporting
- `admin.py`: Administrative functions
- `tasks.py`: Task management
- `memory.py`: Memory system
- `settings.py`: Configuration management
- `tools.py`: Tool management and configuration

### 2. Core Modules (`modules/`)
- `models.py`: Database models and relationships
- `langchain_agents.py`: **Adaptive Agent System** - Provider-aware agent creation and response parsing
- `cascading_config.py`: Hierarchical configuration management
- `tool_registry_manager.py`: Tool registry and capability management
- `vector_search.py`: Vector database integration and RAG capabilities

## Adaptive Agent System

### Overview
The Adaptive Agent System provides provider-aware, model-specific agent creation that automatically configures the optimal response format and agent type based on the provider, model, and available tools.

### Key Components

#### 1. AgentCapabilityManager
- **Provider Detection**: Automatically detects capabilities for different LLM providers
- **Model-Specific Configuration**: Tailors settings based on specific model capabilities
- **Tool Integration**: Determines optimal agent type based on tool availability

#### 2. AdaptiveResponseParser
- **Format Detection**: Auto-detects response format (ReAct, natural, function calling)
- **Provider-Specific Parsing**: Handles different response formats gracefully
- **Graceful Fallbacks**: Falls back to natural responses when parsing fails

#### 3. AdaptiveAgentFactory
- **Optimal Configuration**: Automatically selects best agent type and response format
- **Provider Compatibility**: Ensures agents work with their specific provider's capabilities
- **Tool-Aware Decisions**: Creates appropriate agent type based on tool availability

### Supported Providers and Configurations

| Provider | Model Examples | Agent Type | Response Format | Tool Support |
|----------|----------------|------------|-----------------|--------------|
| OpenAI | GPT-4, GPT-3.5 | Function Calling | Function Calling/ReAct | ✅ Full |
| Anthropic | Claude-3 | ReAct | ReAct | ✅ Full |
| Gemini | Gemini-1.5 | ReAct | ReAct | ✅ Full |
| Ollama | Llama3.2, Mistral | ReAct/Conversational | ReAct/Natural | ✅ Limited |
| HuggingFace | Various | Conversational | Natural | ❌ None |
| DeepSeek | DeepSeek-Coder | ReAct | ReAct | ✅ Full |
| Mistral | Mistral-Large | ReAct | ReAct | ✅ Full |
| Groq | Llama3-8b | Conversational | Natural | ❌ None |

### Configuration Options

#### Response Formats
- **`auto`**: Automatically detects optimal format based on provider/model
- **`react`**: ReAct format with Thought/Action/Action Input/Final Answer
- **`natural`**: Natural conversation responses
- **`function_calling`**: Native function calling (OpenAI-style)

#### Agent Types
- **`function_calling`**: Uses native function calling capabilities
- **`react`**: Traditional ReAct agent with tool usage
- **`conversational`**: Simple conversational agent without tools

### Benefits
- **Scalable**: Works across all providers without hardcoded assumptions
- **Model-Aware**: Automatically configures based on model capabilities
- **Tool-Aware**: Gracefully handles agents with or without tools
- **User-Configurable**: Allows manual override of auto-detection
- **Graceful Degradation**: Falls back to simpler modes when needed

### 3. Providers (`modules/providers/`)
- `openai.py`: OpenAI integration
- `anthropic.py`: Anthropic Claude integration
- `gemini.py`: Google Gemini integration
- `ollama.py`: Ollama local models
- `factory.py`: Provider factory pattern

### 4. Tool Management System
- **Tool Registry**: Centralized tool definitions and metadata
- **Ecosystem Tool Configs**: Per-ecosystem tool configurations
- **System Tools**: Admin-only tools with ecosystem restrictions
- **Tool Prompts**: Dynamic prompt assembly with tool-specific instructions
- **JSON Configuration**: Advanced configuration with validation

## Data Flow

### 1. Chat Flow
1. User initiates conversation in frontend
2. Frontend sends request to `/api/conversations`
3. Backend creates conversation record
4. Messages are streamed via WebSocket
5. Agent processes messages using configured provider
6. **Dynamic Prompt Assembly**: System + Ecosystem + Tool-specific prompts
7. Responses are streamed back to frontend
8. Analytics are collected for cost and usage tracking

### 2. Tool Configuration Flow
1. Admin configures tools in `/ecosystem/admin/tools`
2. Tool settings are stored in `ecosystem_tool_configs`
3. **Cascading Config**: Inherits from system defaults
4. **JSON Editor**: Validates and formats configuration
5. **System Tool Toggle**: Restricts tools to admin ecosystem
6. Settings are applied to agent conversations

### 3. Analytics Flow
1. Scheduled tasks collect analytics data
2. System monitoring collects real-time metrics
3. Data is stored in analytics tables
4. Dashboard queries analytics data
5. Real-time updates via API endpoints

### 4. Task Scheduling Flow
1. Tasks are defined in scheduler
2. Tasks run on schedule or manually
3. Results are stored and logged
4. Analytics are updated based on task execution

## Security Architecture

### Authentication
- JWT tokens with expiration
- Refresh token mechanism
- Role-based permissions
- Ecosystem membership validation

### Data Protection
- Ecosystem isolation
- Input validation and sanitization
- SQL injection prevention
- XSS protection

### API Security
- Rate limiting
- CORS configuration
- Request validation
- Error handling without information leakage

## Performance Considerations

### Backend Optimization
- Database connection pooling
- Query optimization with indexes
- Lazy loading for heavy operations
- Caching strategies (planned)

### Frontend Optimization
- React Query for efficient data fetching
- Component lazy loading
- Bundle optimization
- Real-time updates via WebSocket

### System Monitoring
- Real-time CPU, memory, disk monitoring
- Database performance metrics
- API response time tracking
- Error rate monitoring

## Deployment Architecture

### Development Environment
- Docker Compose for local development
- Hot reloading for frontend and backend
- Local PostgreSQL database
- Volume mounting for code changes

### Production Considerations
- Container orchestration (Kubernetes ready)
- Database clustering
- Load balancing with Nginx
- Monitoring and logging aggregation
- Backup and disaster recovery

## Integration Points

### External APIs
- OpenAI API for GPT models
- Anthropic API for Claude models
- Google Gemini API
- Tavily for web search
- DuckDuckGo for web search

### Internal Services
- Task scheduler for background jobs
- Analytics collector for metrics
- Cost tracker for usage billing
- System monitor for health checks

## Scalability Design

### Horizontal Scaling
- Stateless API design
- Database connection pooling
- Load balancer ready
- Container-based deployment

### Vertical Scaling
- Resource monitoring and optimization
- Database query optimization
- Caching layer (planned)
- CDN for static assets (planned)

## Monitoring and Observability

### System Monitoring
- Real-time CPU, memory, disk usage
- Database performance metrics
- API response times
- Error rates and logs

### Business Metrics
- User engagement analytics
- Agent usage patterns
- Cost tracking per ecosystem
- Conversation analytics

### Logging
- Structured logging with context
- Error tracking and alerting
- Performance monitoring
- Audit trail for compliance

## Future Architecture Considerations

### Microservices Migration
- Service decomposition strategy
- Inter-service communication
- Service mesh implementation
- Distributed tracing

### AI/ML Pipeline
- Model training infrastructure
- Model versioning and deployment
- A/B testing framework
- Model monitoring and alerting

### Enterprise Features
- SSO integration
- Advanced compliance features
- Multi-region deployment
- Advanced security features 