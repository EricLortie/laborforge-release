# LaborForge Deployment Documentation

**Status**: Production-ready deployment guides for multi-service AI platform  
**Last Updated**: 2025-10-18  
**Version**: 1.0.0

---

## Overview

This directory contains comprehensive deployment documentation for LaborForge, a complex AI platform with:
- **9+ Services**: FastAPI backend, React frontend, PostgreSQL, Redis, Vector DBs (Chroma/Qdrant/Milvus), Ollama, Voice service, MCP servers
- **Advanced AI Stack**: LangGraph with PostgreSQL checkpointing, multi-provider LLM support, vector embeddings, RAG capabilities
- **Multi-Tenant Architecture**: Ecosystem-level isolation, dynamic configuration, cascading settings
- **Stateful Operations**: Persistent PostgreSQL with pgvector, Redis caching, vector database storage

---

## Quick Navigation

### For Immediate Deployment

| Your Need | Recommended Guide | Time to Deploy |
|-----------|------------------|----------------|
| **MVP Testing** | [Railway Quick Start](./hosting-providers/railway.md) | < 1 hour |
| **Production Launch** | [GCP Cloud Run Guide](./hosting-providers/gcp-cloud-run.md) | 1-2 days |
| **Self-Hosted** | [Docker Compose Production](./configurations/docker-compose-prod.md) | 2-4 hours |
| **Enterprise** | [AWS ECS Guide](./hosting-providers/aws-ecs.md) | 3-5 days |

### By Deployment Stage

#### Stage 1: MVP Validation (No Users Yet)
**Current Status**: ✅ You are here  
→ [Railway Deployment](./hosting-providers/railway.md)
- Deploy in < 1 hour
- Cost: $20-100/month
- Perfect for user validation
- Easy rollbacks

#### Stage 2: Early Production (< 1,000 users)
→ [GCP Cloud Run](./hosting-providers/gcp-cloud-run.md)
- Serverless scaling
- Pay-per-use model
- Cost: $185-440/month
- GPU access for Ollama

#### Stage 3: Scale-Up (1,000-10,000 users)
→ [GCP with Kubernetes](./hosting-providers/gcp-kubernetes.md)
- Horizontal scaling
- Advanced orchestration
- Cost: $500-2,000/month

#### Stage 4: Enterprise (10,000+ users)
→ [Multi-Cloud Architecture](./architectures/multi-cloud.md)
- High availability
- Disaster recovery
- Global distribution

---

## Documentation Structure

```
docs/deployment/
├── README.md                          # This file
├── hosting-providers/                 # Platform-specific guides
│   ├── railway.md                     # Quick MVP deployment
│   ├── gcp-cloud-run.md              # Production serverless
│   ├── gcp-kubernetes.md             # Production orchestrated
│   ├── aws-ecs.md                    # AWS container service
│   ├── azure-container-instances.md  # Azure containers
│   ├── digitalocean.md               # DO App Platform
│   └── comparison.md                 # Side-by-side comparison
├── configurations/                    # Config files & templates
│   ├── docker-compose-prod.yml       # Production compose
│   ├── docker-compose-gcp.yml        # GCP-optimized compose
│   ├── docker-compose-aws.yml        # AWS-optimized compose
│   └── environment-templates/        # Environment configs
├── requirements/                      # Integration requirements
│   ├── dependencies.md               # All service dependencies
│   ├── external-apis.md              # API key requirements
│   ├── database-setup.md             # PostgreSQL setup guide
│   ├── vector-databases.md           # Vector DB configuration
│   └── resource-requirements.md     # CPU/RAM/storage needs
├── ci-cd/                            # Automation pipelines
│   ├── github-actions.md             # GitHub Actions workflows
│   ├── gitlab-ci.md                  # GitLab CI configuration
│   └── deployment-scripts.md        # Bash deployment scripts
├── architectures/                    # Reference architectures
│   ├── microservices.md              # Service breakdown
│   ├── multi-cloud.md                # Multi-cloud patterns
│   └── high-availability.md          # HA setup guide
├── monitoring/                       # Observability setup
│   ├── logging.md                    # Structured logging
│   ├── metrics.md                    # Prometheus/monitoring
│   └── alerting.md                   # Alert configuration
├── security/                         # Security hardening
│   ├── secrets-management.md         # API key security
│   ├── network-security.md           # Firewall/VPC setup
│   └── compliance.md                 # Security compliance
└── troubleshooting/                  # Common issues
    ├── deployment-issues.md          # Deployment problems
    ├── performance-tuning.md         # Optimization guide
    └── rollback-procedures.md        # Emergency rollback
```

---

## Critical Deployment Considerations

### 1. **LangGraph Checkpointing** ⚠️
**Requirement**: PostgreSQL 15+ with `langgraph-checkpoint-postgres`

LaborForge uses LangGraph for ALL conversations (single-agent and multi-agent) with PostgreSQL-backed state persistence. This is **non-negotiable**.

**What you need**:
- PostgreSQL 15+ with pgvector extension
- Three additional tables: `checkpoints`, `checkpoint_writes`, `checkpoint_blobs`
- Async PostgreSQL driver: `psycopg[binary,pool]>=3.1.0`
- Package: `langgraph-checkpoint-postgres>=2.0.0`

**Migration**:
```bash
# Already handled in Alembic migrations
docker compose exec api alembic upgrade head
```

See: [LangGraph Integration Requirements](./requirements/langgraph-setup.md)

---

### 2. **Vector Database Selection** ⚠️
**Requirement**: At least ONE vector database provider

LaborForge supports multiple vector databases for RAG capabilities:

| Provider | Type | Best For | Deployment |
|----------|------|----------|-----------|
| **ChromaDB** | Local | Development, Small scale | Docker container |
| **Qdrant** | Local/Cloud | Production, Medium scale | Docker or Cloud |
| **Milvus** | Local/Cloud | Enterprise, Large scale | Kubernetes |
| **PGVector** | PostgreSQL Extension | Simplicity, ACID compliance | With PostgreSQL |

**Default**: ChromaDB (already configured in `docker-compose.dev.yml`)

**Production Recommendation**: Qdrant Cloud or self-hosted Qdrant

See: [Vector Database Configuration](./requirements/vector-databases.md)

---

### 3. **External API Dependencies** ⚠️
**Requirement**: API keys for LLM providers

Minimum required for basic functionality:
- **OpenAI** OR **Anthropic** OR **Ollama** (self-hosted)
- At least ONE provider configured per ecosystem

Optional integrations:
- Google Gemini
- OpenRouter
- HuggingFace
- ElevenLabs (voice)
- Deepgram (speech-to-text)
- HeyGen (video generation)

**Configuration**: 
- Development: `config/api_keys.yaml`
- Production: Use secrets management (Google Secret Manager, AWS Secrets Manager, etc.)

See: [External API Requirements](./requirements/external-apis.md)

---

### 4. **Resource Requirements** ⚠️

#### Minimum (Development)
- **RAM**: 8GB system memory
- **CPU**: 4 cores
- **Disk**: 20GB
- **Services**: API, Frontend, PostgreSQL, Redis, ChromaDB

#### Recommended (Production - Small)
- **RAM**: 16GB
- **CPU**: 8 cores
- **Disk**: 100GB SSD
- **Services**: All services + Ollama (optional)

#### Recommended (Production - Medium)
- **RAM**: 32GB
- **CPU**: 16 cores
- **Disk**: 500GB SSD
- **Services**: All services + load balancing

See: [Resource Requirements Detail](./requirements/resource-requirements.md)

---

### 5. **Persistent Storage** ⚠️

**Critical Data** (MUST persist):
- PostgreSQL data volume
- Vector database storage
- Redis data (if using persistence)
- Uploaded documents (`/app/data/uploads`)
- Application logs (`/app/logs`)

**Backup Strategy**:
- PostgreSQL: Daily automated backups
- Vector DB: Weekly snapshots
- File storage: Daily incremental backups

See: [Backup and Recovery](./monitoring/backup-recovery.md)

---

## Deployment Workflow

### Pre-Deployment Checklist

```bash
# 1. Verify all dependencies in requirements.txt
✓ langgraph>=0.6.6
✓ langgraph-checkpoint-postgres>=2.0.0
✓ psycopg[binary,pool]>=3.1.0
✓ All LLM provider packages

# 2. Verify database migrations
docker compose exec api alembic current
docker compose exec api alembic upgrade head

# 3. Verify API keys configuration
# Check config/api_keys.yaml has at least one provider

# 4. Verify vector database is accessible
# ChromaDB: http://localhost:8001/api/v1/heartbeat
# Qdrant: http://localhost:6333/health

# 5. Test local build
docker compose -f docker/docker-compose.dev.yml up -d
# Wait for health checks
docker compose ps
```

### Deployment Steps (General)

1. **Choose Platform**: Railway (MVP) or GCP (Production)
2. **Configure Secrets**: Set up secrets management
3. **Deploy Infrastructure**: Databases, storage, networking
4. **Deploy Application**: API, Frontend, supporting services
5. **Run Migrations**: Apply database migrations
6. **Seed Data**: Import system data (providers, models, etc.)
7. **Verify Health**: Check all health endpoints
8. **Monitor**: Set up logging and alerting
9. **Scale**: Adjust resources based on usage

---

## Platform Comparisons

### Development/MVP Stage

| Platform | Deploy Time | Cost/Month | Complexity | Best For |
|----------|-------------|------------|------------|----------|
| **Railway** | < 1 hour | $20-100 | ⭐ Low | MVP validation |
| **DigitalOcean** | 2-4 hours | $50-150 | ⭐⭐ Medium | Small production |
| **Render** | 1-2 hours | $30-120 | ⭐ Low | Simple deployments |

### Production Stage

| Platform | Deploy Time | Cost/Month | Complexity | Best For |
|----------|-------------|------------|------------|----------|
| **GCP Cloud Run** | 1-2 days | $185-440 | ⭐⭐⭐ Medium | Serverless scale |
| **AWS ECS** | 3-5 days | $300-600 | ⭐⭐⭐⭐ High | Enterprise ready |
| **GCP Kubernetes** | 5-7 days | $500-2000 | ⭐⭐⭐⭐⭐ Very High | Large scale |
| **Azure ACI** | 2-3 days | $250-500 | ⭐⭐⭐ Medium | Azure ecosystem |

**Detailed Comparison**: [Platform Comparison Matrix](./hosting-providers/comparison.md)

---

## Quick Start Recommendations

### You are currently in MVP stage with no production users

**Recommended Path**:

1. **Week 1: Railway MVP** 
   - Deploy to Railway for immediate testing
   - Cost: $20-100/month
   - Guide: [Railway Quick Start](./hosting-providers/railway.md)

2. **Month 1-3: Validate & Iterate**
   - Focus on product development
   - Collect user feedback
   - Optimize features

3. **Month 3-6: Plan Production Migration**
   - Set up GCP project
   - Design production architecture
   - Test migration process

4. **Month 6+: Production Migration**
   - Migrate to GCP Cloud Run
   - Scale based on actual usage
   - Implement monitoring and alerts

---

## Integration-Specific Guides

### LangGraph & Conversation System
- [LangGraph Deployment Requirements](./requirements/langgraph-setup.md)
- [PostgreSQL Checkpointing Setup](./requirements/database-setup.md#langgraph-checkpointing)
- [Conversation State Management](./architectures/conversation-state.md)

### Vector Databases & RAG
- [Vector Database Selection Guide](./requirements/vector-databases.md)
- [ChromaDB Production Setup](./configurations/chroma-production.md)
- [Qdrant Cloud Integration](./configurations/qdrant-cloud.md)
- [Milvus Kubernetes Deployment](./configurations/milvus-kubernetes.md)

### LLM Provider Integration
- [Multi-Provider Setup](./requirements/external-apis.md#llm-providers)
- [Ollama Self-Hosted Deployment](./configurations/ollama-production.md)
- [OpenRouter Integration](./configurations/openrouter.md)
- [Dynamic Provider Configuration](./architectures/provider-architecture.md)

### Voice Services
- [Voice Sidecar Deployment](./configurations/voice-service.md)
- [ElevenLabs Integration](./requirements/external-apis.md#voice-providers)
- [Deepgram STT Setup](./configurations/deepgram-setup.md)

### MCP (Model Context Protocol) Servers
- [MCP Admin Server](./configurations/mcp-admin.md)
- [MCP Runtime Gateway](./configurations/mcp-runtime.md)
- [HeyGen Video Integration](./configurations/heygen-mcp.md)

---

## Environment-Specific Configuration

### Development (`docker-compose.dev.yml`)
- Hot-reloading enabled
- Debug logging
- Local file storage
- Host-mounted volumes
- Resource limits: Relaxed

### Staging
- Production-like environment
- SSL/HTTPS required
- Managed databases
- Cloud file storage
- Resource limits: Moderate

### Production
- No hot-reloading
- Structured logging
- Multi-region databases
- CDN for static assets
- Resource limits: Optimized
- Auto-scaling enabled
- Health checks & monitoring

See: [Environment Configuration Guide](./configurations/environment-configs.md)

---

## Security Considerations

### Secrets Management
- **Never commit** `config/api_keys.yaml`
- Use cloud secrets managers in production
- Rotate API keys regularly
- Use separate keys per environment

### Network Security
- Enable HTTPS/TLS in production
- Use VPC/private networks
- Implement firewall rules
- Enable DDoS protection

### Access Control
- Implement proper authentication
- Use least-privilege IAM roles
- Enable audit logging
- Regular security updates

See: [Security Hardening Guide](./security/)

---

## Monitoring & Observability

### Required Monitoring
- **Health Checks**: All services
- **Performance Metrics**: Response times, throughput
- **Error Rates**: 4xx, 5xx errors
- **Resource Usage**: CPU, memory, disk
- **Database Performance**: Query times, connections

### Recommended Tools
- **GCP**: Cloud Monitoring + Cloud Logging
- **AWS**: CloudWatch + X-Ray
- **Self-Hosted**: Prometheus + Grafana + Loki

See: [Monitoring Setup Guide](./monitoring/)

---

## Support & Troubleshooting

### Common Issues
- [Container fails to start](./troubleshooting/deployment-issues.md#container-startup)
- [Database connection errors](./troubleshooting/deployment-issues.md#database-connection)
- [Out of memory errors](./troubleshooting/performance-tuning.md#memory-issues)
- [Slow API responses](./troubleshooting/performance-tuning.md#api-performance)

### Getting Help
1. Check [Troubleshooting Guide](./troubleshooting/)
2. Review [Deployment Issues](./troubleshooting/deployment-issues.md)
3. Check Docker logs: `docker compose logs -f [service]`
4. Verify health endpoints: `/health`, `/ready`

---

## Next Steps

### For MVP Deployment (Start Here)
1. Read [Railway Quick Start](./hosting-providers/railway.md)
2. Prepare your API keys
3. Deploy to Railway
4. Test all functionality
5. Iterate and improve

### For Production Planning
1. Review [GCP Cloud Run Guide](./hosting-providers/gcp-cloud-run.md)
2. Understand [Resource Requirements](./requirements/resource-requirements.md)
3. Plan [CI/CD Pipeline](./ci-cd/github-actions.md)
4. Design [Monitoring Strategy](./monitoring/)
5. Review [Security Checklist](./security/)

---

## Version History

| Version | Date | Changes |
|---------|------|---------|
| 1.0.0 | 2025-10-18 | Initial deployment documentation |

---

## Related Documentation

- [Project Architecture](../architecture/AI_AGENT_REFERENCE_INDEX.md)
- [Development Guide](../development/DEVELOPMENT_GUIDE.md)
- [Docker Setup](../development/DOCKER_SETUP.md)
- [LangGraph Implementation](../features/LANGGRAPH_IMPLEMENTATION.md)
- [Testing Guide](../testing/TESTING_AND_DEPLOYMENT.md)

---

*This deployment documentation considers the full complexity of LaborForge's multi-service AI platform, including LangGraph checkpointing, vector databases, multi-provider LLM support, voice services, and MCP integration.*
































