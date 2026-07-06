# LaborForge Documentation Index

**Last Updated**: October 3, 2025

This is the master index for all LaborForge documentation. All documentation is organized in logical subdirectories for easy navigation.

---

## 📁 Directory Structure

### 🏗️ Architecture (`architecture/`)
System architecture, database schema, and technical design documentation.

**Key Documentation**:
- [API Documentation](architecture/API_DOCUMENTATION.md)
- [System Architecture](architecture/ARCHITECTURE.md)
- [Database Schema](architecture/DATABASE_SCHEMA.md)
- [Frontend Architecture](architecture/FRONTEND_ARCHITECTURE.md)
- [Model Flow Architecture](architecture/model-flow-architecture.md)
- [Model Configuration Analysis](architecture/model-configuration-analysis.md)
- [Modules Documentation](architecture/MODULES_DOCUMENTATION.md) - 70+ module docs
- [File Storage Architecture](architecture/file-storage-architecture.md)

**Module-Specific Docs**: `architecture/modules/` contains detailed documentation for all backend modules and API endpoints.

---

### 🛠️ Development (`development/`)
Developer guides, tools, and development-related documentation.

**Key Documentation**:
- [Development Guide](development/DEVELOPMENT_GUIDE.md) - Getting started guide
- [Docker Setup](development/DOCKER_SETUP.md) - Containerization
- [Git Hooks Management](development/git-hooks-management.md)
- [Performance Optimization](development/performance-optimization.md)
- [Production Readiness](development/production-readiness.md)
- [Error Handling Guide](development/error-handling-guide.md)
- [Memory Management](development/memory-management.md)

**Specialized Topics**:
- `development/launcher/` - Launcher system architecture and roadmaps
- `development/langgraph-migration/` - LangGraph integration
- `development/logging-standards/` - Logging best practices

---

### 🔄 Operations (`operations/`)
Running and maintaining the platform: resets, backups, data lifecycle.

**Key Documentation**:
- [Reset & Data Preservation](operations/RESET_AND_DATA_PRESERVATION.md) - What survives a `lf reset`, credential re-seeding, the `snapshot_first` backup path, and manual export. See also [Data Export & Portability](security-compliance/DATA_EXPORT.md).

---

### ✨ Features (`features/`)
Documentation for active, production-ready features.

**Active Features**:
- [MCP Admin System](features/mcp-admin-system/) - ✅ Agent-driven model metadata management (Complete)
- [Codebase Analysis Agent](features/codebase-analysis-agent/) - 🚧 Automated codebase analysis (v1.0 Basic → v2.0 In Design)
  - [Architecture](features/codebase-analysis-agent/ARCHITECTURE.md) - v2.0 comprehensive design
  - [Implementation Plan](features/codebase-analysis-agent/IMPLEMENTATION_PLAN.md) - v2.0 development roadmap
- [Live2D Avatar Integration](features/LIVE2D_INTEGRATION_SUMMARY.md) - 📋 Visual avatars for agents with AI self-design (Planning)
  - [Implementation Map](features/LIVE2D_AVATAR_INTEGRATION_MAP.md) - Complete technical specification
  - [Technical Guide](features/LIVE2D_TECHNICAL_IMPLEMENTATION.md) - Code examples and implementation
  - [API Specification](features/LIVE2D_API_SPECIFICATION.md) - Endpoint documentation
  - [Quick Start](features/LIVE2D_QUICKSTART.md) - Getting started guide
- [Voice Chat](features/voice-chat/) - Real-time voice conversations with agents
- [OAuth2 Integration](features/oauth2/) - OAuth2 authentication for external integrations
- [Smart Chunking](features/smart-chunking/) - Intelligent document chunking
- [Enhanced Tool Calling](features/enhanced-tool-calling/) - Advanced agent tool capabilities
- [Typing Indicator](features/typing-indicator/) - Chat typing indicators
- [Debates System](features/DEBATES.md) - Multi-agent debates
- [LangChain Integration](features/LANGCHAIN_IMPLEMENTATION_PLAN.md)
- [LangGraph Implementation](features/LANGGRAPH_IMPLEMENTATION.md)
- [Tool Strategy](features/TOOL_STRATEGY.md)

---

### 🔮 Future Projects (`future-projects/`)
Documentation for planned features, improvements, and strategic initiatives.

**Organization**:
- `planned-features/` - Detailed feature specifications ready for implementation
- `implementation/` - In-depth implementation guides for upcoming features
- `strategic/` - High-level strategic planning documents
- `roadmaps/` - Feature roadmaps and timelines

**Key Projects**:
- [MCP Integration](future-projects/planned-features/mcp-integration/) - Model Context Protocol server integration (IN PROGRESS)
- [Document Extraction Enhancement](future-projects/planned-features/document-extraction-enhancement/)
- [Granular Public Access Control](future-projects/planned-features/granular-public-access-control/)
- [HuggingFace Enhancements](future-projects/planned-features/huggingface-enhancements/)
- [LiteLLM Advanced Features](future-projects/planned-features/litellm/)
- [Project Management Providers](future-projects/implementation/project-management-providers/)
- [Advanced Agent Orchestration](future-projects/implementation/advanced-agent-orchestration/)

---

### 📜 Implementation History (`implementation-history/`)
Archive of completed implementation summaries and historical development documentation.

**Purpose**: Historical reference for design decisions, implementation patterns, and change tracking.

**Key Summaries**:
- [Model Resolution Implementation](implementation-history/model-resolution-implementation.md)
- [LiteLLM Native Streaming](implementation-history/litellm-native-streaming.md)
- [Frontend Phase 1 Completion](implementation-history/PHASE_1_FRONTEND_COMPLETION_SUMMARY.md)
- [Tools Implementation](implementation-history/) - Backend, frontend, and LangChain tools
- [Vector DB Implementation](implementation-history/) - Phases 1-4

**Note**: For active feature documentation, see `/docs/features/`

---

### 🗄️ Archive (`archive/`)
Obsolete, deprecated, or historically significant documentation no longer actively maintained.

**Archived Content**:
- [n8n Integration](archive/n8n-integration/) - Removed n8n workflow integration
- [ElevenLabs ConvAI](archive/agent-providers/elevenlabs-convai/) - Original voice integration (superseded)

**⚠️ Warning**: Archive documentation is NOT actively maintained and may contain outdated information.

---

### 📋 Project Management (`project-management/`)
Project planning, roadmaps, version control, and management documentation.

**Key Documentation**:
- [Version Control](project-management/version-control/) - Changelog and version tracking
- [LaborForge Action Plan](project-management/LABORFORGE_ACTION_PLAN.md)
- [RAG Implementation Roadmap](project-management/RAG_IMPLEMENTATION_ROADMAP.md)
- [Settings Optimization Roadmap](project-management/SETTINGS_OPTIMIZATION_ROADMAP.md)
- [Documentation Audit (Oct 3, 2025)](project-management/DOCUMENTATION_AUDIT_2025_10_03.md)

---

### 🔒 Security (`security/` and `security-compliance/`)
Security documentation, compliance frameworks, and security-related guides.

**Key Documentation**:
- [Security Guide](security/SECURITY_GUIDE.md)
- [Compliance Framework](security-compliance/COMPLIANCE_FRAMEWORK.md)
- [Security Monitoring](security-compliance/SECURITY_MONITORING.md)
- [Technical Architecture](security-compliance/TECHNICAL_ARCHITECTURE.md)
- [Data Export](security-compliance/DATA_EXPORT.md)
- [Public Ecosystem](security-compliance/PUBLIC_ECOSYSTEM.md)

---

### 🧪 Testing (`testing/`)
Testing documentation, strategies, and testing-related guides.

**Key Documentation**:
- [Testing Roadmap](testing/testing-roadmap/)
- Test suite documentation for unit, integration, e2e, and performance tests

---

### 🎓 Tutorials (`tutorials/`)
User tutorials, guides, and how-to documentation.

**Key Tutorials**:
- [Analytics Implementation Guide](tutorials/ANALYTICS_IMPLEMENTATION_GUIDE.md)
- [Conversation Memory Guide](tutorials/CONVERSATION_MEMORY_GUIDE.md)
- [Multi-Ecosystem Setup](tutorials/MULTI_ECOSYSTEM_SETUP.md)
- [LangChain Integration Guide](tutorials/LANGCHAIN_INTEGRATION_GUIDE.md)
- [Logging Guide](tutorials/LOGGING_GUIDE.md)
- [Technical Capabilities](tutorials/TECHNICAL_CAPABILITIES.md)

---

### 📦 Installer (`installer/`)
Installer system documentation and deployment guides.

**Key Documentation**:
- [Installer Implementation Status](installer/INSTALLER_IMPLEMENTATION_STATUS.md)
- [Deployment Expansion Roadmap](installer/DEPLOYMENT_EXPANSION_ROADMAP.md)
- [Installer Wrapper Design](installer/INSTALLER_WRAPPER_DESIGN.md)

---

### 🔧 Troubleshooting (`troubleshooting/`)
Troubleshooting guides and problem resolution documentation.

**Key Documentation**:
- [Docker Memory Issues](troubleshooting/DOCKER_MEMORY_ISSUES.md)

---

## 🚀 Quick Start Guides

### For New Developers
1. **Architecture Overview**: [architecture/ARCHITECTURE.md](architecture/ARCHITECTURE.md)
2. **Development Setup**: [development/DEVELOPMENT_GUIDE.md](development/DEVELOPMENT_GUIDE.md)
3. **Docker Setup**: [development/DOCKER_SETUP.md](development/DOCKER_SETUP.md)

### For Feature Development
1. **Browse Active Features**: [features/](features/)
2. **Check Planned Features**: [future-projects/planned-features/](future-projects/planned-features/)
3. **Review Architecture**: [architecture/](architecture/)

### For System Understanding
1. **System Architecture**: [architecture/ARCHITECTURE.md](architecture/ARCHITECTURE.md)
2. **API Documentation**: [architecture/API_DOCUMENTATION.md](architecture/API_DOCUMENTATION.md)
3. **Module Documentation**: [architecture/modules/](architecture/modules/)

### For Tutorials
1. **Getting Started**: [tutorials/MULTI_ECOSYSTEM_SETUP.md](tutorials/MULTI_ECOSYSTEM_SETUP.md)
2. **Technical Capabilities**: [tutorials/TECHNICAL_CAPABILITIES.md](tutorials/TECHNICAL_CAPABILITIES.md)
3. **Specific Features**: Browse [tutorials/](tutorials/)

---

## 📝 Documentation Standards

- **Format**: All documentation in Markdown format
- **Naming**: Use clear, descriptive filenames
- **Structure**: Include table of contents for long documents
- **Maintenance**: Keep documentation up-to-date with code changes
- **Organization**: Follow established directory structure (modular, hierarchical)
- **Status Headers**: Include status, last updated date, and maintainer

**See**: [DOCUMENTATION_STYLE_GUIDE.md](DOCUMENTATION_STYLE_GUIDE.md) for detailed standards

---

## 🔍 Finding Documentation

### By Topic
- **Architecture**: `architecture/`
- **Features**: `features/`
- **Development**: `development/`
- **APIs**: `architecture/API_DOCUMENTATION.md` and `architecture/modules/api/`
- **Tutorials**: `tutorials/`

### By Status
- **Active/Complete**: `features/`
- **In Progress**: `future-projects/planned-features/`
- **Historical**: `implementation-history/`
- **Archived**: `archive/`

### By Type
- **Technical Specs**: `architecture/`
- **Guides**: `tutorials/` and `development/`
- **Planning**: `future-projects/` and `project-management/`
- **Reference**: `architecture/modules/`

---

## 🔄 Recent Changes

### October 3, 2025 - Major Documentation Reorganization
- ✅ Moved 7 root-level docs to appropriate `/docs` subdirectories
- ✅ Created `implementation-history/` (renamed from `completed/`)
- ✅ Consolidated voice chat docs from 10+ locations to single `features/voice-chat/`
- ✅ Archived n8n documentation (n8n integration removed)
- ✅ Moved MCP Admin System to `features/` (marked complete)
- ✅ Merged `archive/` and `archived/` folders
- ✅ Added comprehensive README files for new organizational structure
- ✅ Updated this INDEX.md with current structure

**See**: [project-management/DOCUMENTATION_AUDIT_2025_10_03.md](project-management/DOCUMENTATION_AUDIT_2025_10_03.md) for complete audit details

---

## 🤝 Contributing to Documentation

1. **Follow structure**: Use established directory organization
2. **Check existing docs**: Avoid duplication
3. **Use templates**: See `DOCUMENTATION_STYLE_GUIDE.md`
4. **Update index**: Add new docs to this INDEX.md
5. **Single source of truth**: One canonical location per topic
6. **Status headers**: Include status, date, and maintainer

---

## 📊 Documentation Coverage

- **Architecture**: ✅ Excellent (70+ module docs)
- **Features**: ✅ Comprehensive (all major features documented)
- **Development**: ✅ Complete (guides for all major workflows)
- **Testing**: ⚠️ Needs expansion
- **Troubleshooting**: ⚠️ Growing (add issues as encountered)

---

*This documentation follows modular, hierarchical organizational principles for clarity and maintainability.*
