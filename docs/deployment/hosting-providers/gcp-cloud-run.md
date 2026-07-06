# Google Cloud Platform - Cloud Run Deployment Guide

**Status**: Recommended for Production  
**Deploy Time**: 1-2 days  
**Cost**: $185-440/month  
**Complexity**: ⭐⭐⭐ Medium

---

## Why GCP Cloud Run for LaborForge Production?

GCP Cloud Run is the **optimal production platform** for LaborForge because:

✅ **Containerized**: Native support for your Docker-based architecture  
✅ **Serverless**: Auto-scales to zero when idle, perfect for MVP economics  
✅ **AI-Optimized**: Best-in-class AI/ML integrations (Vertex AI, Gemini)  
✅ **Cost-Effective**: Pay only for requests, not idle time  
✅ **GPU Access**: Easy GPU attachment for Ollama workloads  
✅ **Managed Services**: Cloud SQL, Memorystore, GCS included  
✅ **Global**: Multi-region deployment for low latency  
✅ **Enterprise-Ready**: SLA, support, compliance certifications

---

## Architecture Overview

```
GCP Project: laborforge-production
├── Cloud Run Services
│   ├── api (FastAPI backend)
│   ├── frontend (React/Vite)
│   ├── voice (Voice sidecar)
│   ├── mcp-admin (MCP admin server)
│   └── mcp-runtime (MCP runtime gateway)
├── Cloud SQL for PostgreSQL 15
│   └── Extensions: pgvector
├── Cloud Memorystore for Redis
├── Compute Engine (for vector DBs)
│   ├── chromadb (Container-Optimized OS)
│   └── qdrant (Container-Optimized OS)
├── Cloud Storage
│   ├── Documents bucket
│   ├── Uploads bucket
│   └── Backups bucket
├── Secret Manager
│   └── All API keys and credentials
└── Cloud Operations
    ├── Cloud Logging
    ├── Cloud Monitoring
    └── Cloud Trace
```

---

## Cost Breakdown

### Estimated Monthly Costs (Light Usage)

```
Cloud Run Services:
  API (2 vCPU, 4GB RAM, 1M requests):      $50-80
  Frontend (1 vCPU, 2GB RAM, 500K req):    $20-35
  Voice (0.5 vCPU, 512MB RAM, 10K req):    $5-10
  MCP Services (0.25 vCPU each):           $5-10
  
Managed Databases:
  Cloud SQL (db-custom-2-7680):            $80-120
  Cloud Memorystore (Basic 1GB):           $30-45
  
Compute Engine (Vector DBs):
  e2-standard-2 (ChromaDB):                $50-70
  Persistent SSD (100GB):                  $17
  
Storage:
  Cloud Storage (100GB):                   $10-20
  
Networking:
  Egress (50GB/month):                     $5-10
  Load Balancing:                          $18-25
  
Monitoring & Logging:
  Cloud Operations:                        $10-25

TOTAL:                                     $300-467/month
```

### Cost Optimization Options

**Scale-to-Zero Configuration**:
- Set `min-instances: 0` for API (saves $40-60/month)
- Accept cold start penalty (2-5 seconds)
- Good for MVP with light traffic

**Committed Use Discounts**:
- 1-year commitment: 25% discount
- 3-year commitment: 52% discount
- Apply to Cloud SQL and Compute Engine

**Sustained Use Discounts**:
- Automatic discounts for continuous usage
- Up to 30% off Compute Engine costs

---

## Prerequisites

### Required
- GCP Account with billing enabled
- `gcloud` CLI installed and configured
- Docker installed locally
- Domain name (optional but recommended)
- API keys for LLM providers

### Setup GCP CLI

```bash
# Install gcloud CLI
# macOS
brew install google-cloud-sdk

# Windows
# Download from: https://cloud.google.com/sdk/docs/install

# Linux
curl https://sdk.cloud.google.com | bash

# Initialize and login
gcloud init
gcloud auth login
gcloud auth configure-docker

# Set project
gcloud config set project laborforge-production
```

---

## Step-by-Step Deployment

### Phase 1: Project Setup (30 minutes)

#### 1.1 Create GCP Project

```bash
# Create project
gcloud projects create laborforge-production \
  --name="LaborForge Production"

# Set as default
gcloud config set project laborforge-production

# Link billing account
gcloud billing accounts list
gcloud billing projects link laborforge-production \
  --billing-account=BILLING_ACCOUNT_ID
```

#### 1.2 Enable Required APIs

```bash
# Enable all required APIs
gcloud services enable \
  run.googleapis.com \
  sql-component.googleapis.com \
  sqladmin.googleapis.com \
  redis.googleapis.com \
  compute.googleapis.com \
  storage-api.googleapis.com \
  storage-component.googleapis.com \
  secretmanager.googleapis.com \
  cloudresourcemanager.googleapis.com \
  cloudbuild.googleapis.com \
  artifactregistry.googleapis.com \
  logging.googleapis.com \
  monitoring.googleapis.com \
  cloudtrace.googleapis.com
```

---

### Phase 2: Infrastructure Setup (2-3 hours)

#### 2.1 Create Cloud SQL Instance

```bash
# Create PostgreSQL 15 instance with pgvector
gcloud sql instances create laborforge-db \
  --database-version=POSTGRES_15 \
  --tier=db-custom-2-7680 \
  --region=us-central1 \
  --database-flags=cloudsql.enable_pgvector=on \
  --storage-size=100GB \
  --storage-type=SSD \
  --storage-auto-increase \
  --backup-start-time=03:00 \
  --maintenance-window-day=SUN \
  --maintenance-window-hour=4 \
  --maintenance-release-channel=production

# Wait for instance creation (5-10 minutes)
gcloud sql operations list --instance=laborforge-db

# Set root password
gcloud sql users set-password postgres \
  --instance=laborforge-db \
  --password="SECURE_PASSWORD_HERE"

# Create application database
gcloud sql databases create app_db \
  --instance=laborforge-db

# Enable pgvector extension
gcloud sql connect laborforge-db --user=postgres
# In psql:
CREATE EXTENSION IF NOT EXISTS vector;
\dx
\q
```

#### 2.2 Create Cloud Memorystore (Redis)

```bash
# Create Redis instance
gcloud redis instances create laborforge-cache \
  --size=1 \
  --region=us-central1 \
  --tier=basic \
  --redis-version=redis_7_0

# Get Redis connection details
gcloud redis instances describe laborforge-cache \
  --region=us-central1
```

#### 2.3 Create Cloud Storage Buckets

```bash
# Create buckets for file storage
gcloud storage buckets create gs://laborforge-uploads \
  --location=us-central1 \
  --uniform-bucket-level-access

gcloud storage buckets create gs://laborforge-documents \
  --location=us-central1 \
  --uniform-bucket-level-access

gcloud storage buckets create gs://laborforge-backups \
  --location=us-central1 \
  --uniform-bucket-level-access

# Set lifecycle policies
cat > lifecycle-config.json <<EOF
{
  "lifecycle": {
    "rule": [
      {
        "action": {"type": "Delete"},
        "condition": {"age": 90}
      }
    ]
  }
}
EOF

gcloud storage buckets update gs://laborforge-backups \
  --lifecycle-file=lifecycle-config.json
```

#### 2.4 Setup Secret Manager

```bash
# Store API keys in Secret Manager
echo -n "sk-your-openai-key" | \
  gcloud secrets create openai-api-key \
    --data-file=- \
    --replication-policy=automatic

echo -n "sk-ant-your-anthropic-key" | \
  gcloud secrets create anthropic-api-key \
    --data-file=- \
    --replication-policy=automatic

# Database URL
echo -n "postgresql://postgres:PASSWORD@/app_db?host=/cloudsql/laborforge-production:us-central1:laborforge-db" | \
  gcloud secrets create database-url \
    --data-file=- \
    --replication-policy=automatic

# Add more secrets as needed
gcloud secrets create google-api-key --data-file=-
gcloud secrets create elevenlabs-api-key --data-file=-
gcloud secrets create deepgram-api-key --data-file=-
```

---

### Phase 3: Vector Database Setup (1 hour)

#### 3.1 Deploy ChromaDB on Compute Engine

```bash
# Create Container-Optimized OS instance
gcloud compute instances create-with-container chromadb \
  --container-image=chromadb/chroma:0.5.4 \
  --machine-type=e2-standard-2 \
  --zone=us-central1-a \
  --boot-disk-size=100GB \
  --boot-disk-type=pd-ssd \
  --tags=chromadb-server \
  --container-env=CHROMA_SERVER_HOST=0.0.0.0,CHROMA_SERVER_HTTP_PORT=8000 \
  --container-restart-policy=always

# Create firewall rule (internal only)
gcloud compute firewall-rules create allow-chromadb-internal \
  --direction=INGRESS \
  --priority=1000 \
  --network=default \
  --action=ALLOW \
  --rules=tcp:8000 \
  --source-ranges=10.0.0.0/8 \
  --target-tags=chromadb-server

# Get internal IP
gcloud compute instances describe chromadb \
  --zone=us-central1-a \
  --format='get(networkInterfaces[0].networkIP)'
```

#### 3.2 Alternative: Use Qdrant Cloud

```bash
# Sign up at https://qdrant.tech/cloud/
# Create cluster
# Get API endpoint and key

# Store in Secret Manager
echo -n "https://your-cluster.qdrant.io" | \
  gcloud secrets create qdrant-url --data-file=-

echo -n "your-qdrant-api-key" | \
  gcloud secrets create qdrant-api-key --data-file=-
```

---

### Phase 4: Build and Push Container Images (30 minutes)

#### 4.1 Setup Artifact Registry

```bash
# Create Docker repository
gcloud artifacts repositories create laborforge \
  --repository-format=docker \
  --location=us-central1 \
  --description="LaborForge container images"

# Configure Docker authentication
gcloud auth configure-docker us-central1-docker.pkg.dev
```

#### 4.2 Build and Push API Image

```bash
# From project root
cd /path/to/laborforge

# Build API image
docker build \
  -f docker/Dockerfile \
  -t us-central1-docker.pkg.dev/laborforge-production/laborforge/api:latest \
  -t us-central1-docker.pkg.dev/laborforge-production/laborforge/api:v1.0.0 \
  .

# Push to Artifact Registry
docker push us-central1-docker.pkg.dev/laborforge-production/laborforge/api:latest
docker push us-central1-docker.pkg.dev/laborforge-production/laborforge/api:v1.0.0
```

#### 4.3 Build and Push Frontend Image

```bash
# Build frontend
docker build \
  -f docker/Dockerfile.frontend \
  -t us-central1-docker.pkg.dev/laborforge-production/laborforge/frontend:latest \
  --build-arg VITE_API_URL=https://api.yourdomain.com \
  ./frontend

# Push
docker push us-central1-docker.pkg.dev/laborforge-production/laborforge/frontend:latest
```

#### 4.4 Build and Push Voice Service

```bash
# Build voice service
docker build \
  -f docker/Dockerfile.voice \
  -t us-central1-docker.pkg.dev/laborforge-production/laborforge/voice:latest \
  .

# Push
docker push us-central1-docker.pkg.dev/laborforge-production/laborforge/voice:latest
```

---

### Phase 5: Deploy to Cloud Run (1 hour)

#### 5.1 Deploy API Service

```bash
# Deploy API with Cloud SQL connection
gcloud run deploy api \
  --image=us-central1-docker.pkg.dev/laborforge-production/laborforge/api:latest \
  --platform=managed \
  --region=us-central1 \
  --allow-unauthenticated \
  --memory=4Gi \
  --cpu=2 \
  --min-instances=0 \
  --max-instances=10 \
  --timeout=300 \
  --concurrency=80 \
  --add-cloudsql-instances=laborforge-production:us-central1:laborforge-db \
  --set-env-vars="ENVIRONMENT=production,PYTHONUNBUFFERED=1" \
  --set-secrets="DATABASE_URL=database-url:latest,OPENAI_API_KEY=openai-api-key:latest,ANTHROPIC_API_KEY=anthropic-api-key:latest" \
  --service-account=laborforge-api@laborforge-production.iam.gserviceaccount.com

# Get service URL
gcloud run services describe api \
  --region=us-central1 \
  --format='value(status.url)'
```

#### 5.2 Deploy Frontend Service

```bash
# Deploy frontend
gcloud run deploy frontend \
  --image=us-central1-docker.pkg.dev/laborforge-production/laborforge/frontend:latest \
  --platform=managed \
  --region=us-central1 \
  --allow-unauthenticated \
  --memory=2Gi \
  --cpu=1 \
  --min-instances=1 \
  --max-instances=5 \
  --timeout=60 \
  --port=3000

# Get service URL
gcloud run services describe frontend \
  --region=us-central1 \
  --format='value(status.url)'
```

#### 5.3 Deploy Voice Service

```bash
# Deploy voice sidecar
gcloud run deploy voice \
  --image=us-central1-docker.pkg.dev/laborforge-production/laborforge/voice:latest \
  --platform=managed \
  --region=us-central1 \
  --no-allow-unauthenticated \
  --memory=512Mi \
  --cpu=0.5 \
  --min-instances=0 \
  --max-instances=3 \
  --set-secrets="ELEVENLABS_API_KEY=elevenlabs-api-key:latest"
```

---

### Phase 6: Database Migrations (15 minutes)

```bash
# Run migrations via Cloud Run Jobs
gcloud run jobs create db-migrate \
  --image=us-central1-docker.pkg.dev/laborforge-production/laborforge/api:latest \
  --region=us-central1 \
  --add-cloudsql-instances=laborforge-production:us-central1:laborforge-db \
  --set-secrets="DATABASE_URL=database-url:latest" \
  --command="alembic" \
  --args="upgrade,head" \
  --memory=1Gi \
  --cpu=1 \
  --max-retries=3

# Execute migration
gcloud run jobs execute db-migrate --region=us-central1

# Verify
gcloud run jobs executions list \
  --job=db-migrate \
  --region=us-central1
```

---

### Phase 7: Seed Initial Data (15 minutes)

```bash
# Create seeding job
gcloud run jobs create seed-data \
  --image=us-central1-docker.pkg.dev/laborforge-production/laborforge/api:latest \
  --region=us-central1 \
  --add-cloudsql-instances=laborforge-production:us-central1:laborforge-db \
  --set-secrets="DATABASE_URL=database-url:latest,OPENAI_API_KEY=openai-api-key:latest" \
  --command="python" \
  --args="-m,modules.seed_provider_system" \
  --memory=2Gi \
  --cpu=1 \
  --task-timeout=600

# Execute seeding
gcloud run jobs execute seed-data --region=us-central1

# Seed ecosystems
gcloud run jobs create seed-ecosystems \
  --image=us-central1-docker.pkg.dev/laborforge-production/laborforge/api:latest \
  --region=us-central1 \
  --add-cloudsql-instances=laborforge-production:us-central1:laborforge-db \
  --set-secrets="DATABASE_URL=database-url:latest" \
  --command="python" \
  --args="-m,modules.seed_ecosystems"

gcloud run jobs execute seed-ecosystems --region=us-central1
```

---

### Phase 8: Configure Load Balancing & SSL (1 hour)

#### 8.1 Create Load Balancer

```bash
# Reserve static IP
gcloud compute addresses create laborforge-ip \
  --global

# Get IP address
gcloud compute addresses describe laborforge-ip \
  --global \
  --format='value(address)'

# Create Network Endpoint Groups
gcloud compute network-endpoint-groups create api-neg \
  --region=us-central1 \
  --network-endpoint-type=serverless \
  --cloud-run-service=api

gcloud compute network-endpoint-groups create frontend-neg \
  --region=us-central1 \
  --network-endpoint-type=serverless \
  --cloud-run-service=frontend

# Create backend services
gcloud compute backend-services create api-backend \
  --global \
  --protocol=HTTPS \
  --enable-cdn

gcloud compute backend-services add-backend api-backend \
  --global \
  --network-endpoint-group=api-neg \
  --network-endpoint-group-region=us-central1

gcloud compute backend-services create frontend-backend \
  --global \
  --protocol=HTTPS \
  --enable-cdn

gcloud compute backend-services add-backend frontend-backend \
  --global \
  --network-endpoint-group=frontend-neg \
  --network-endpoint-group-region=us-central1

# Create URL map
gcloud compute url-maps create laborforge-lb \
  --default-service=frontend-backend

gcloud compute url-maps add-path-matcher laborforge-lb \
  --path-matcher-name=api-matcher \
  --default-service=frontend-backend \
  --path-rules="/api/*=api-backend,/health=api-backend"

# Create SSL certificate
gcloud compute ssl-certificates create laborforge-cert \
  --domains=yourdomain.com,www.yourdomain.com

# Create HTTPS proxy
gcloud compute target-https-proxies create laborforge-https-proxy \
  --url-map=laborforge-lb \
  --ssl-certificates=laborforge-cert

# Create forwarding rule
gcloud compute forwarding-rules create laborforge-https-rule \
  --global \
  --target-https-proxy=laborforge-https-proxy \
  --address=laborforge-ip \
  --ports=443

# Redirect HTTP to HTTPS
gcloud compute url-maps import laborforge-lb-http \
  --global \
  --source=/dev/stdin <<EOF
name: laborforge-lb-http
defaultUrlRedirect:
  httpsRedirect: true
  redirectResponseCode: MOVED_PERMANENTLY_DEFAULT
EOF

gcloud compute target-http-proxies create laborforge-http-proxy \
  --url-map=laborforge-lb-http \
  --global

gcloud compute forwarding-rules create laborforge-http-rule \
  --global \
  --target-http-proxy=laborforge-http-proxy \
  --address=laborforge-ip \
  --ports=80
```

#### 8.2 Update DNS

```
# Add these DNS records to your domain:
A     yourdomain.com       -> [STATIC_IP]
CNAME www.yourdomain.com   -> yourdomain.com
```

---

### Phase 9: Monitoring & Logging (30 minutes)

#### 9.1 Create Monitoring Dashboard

```bash
# Create custom dashboard
gcloud monitoring dashboards create --config-from-file=- <<EOF
{
  "displayName": "LaborForge Production",
  "mosaicLayout": {
    "columns": 12,
    "tiles": [
      {
        "width": 6,
        "height": 4,
        "widget": {
          "title": "API Request Count",
          "xyChart": {
            "dataSets": [{
              "timeSeriesQuery": {
                "timeSeriesFilter": {
                  "filter": "resource.type=\"cloud_run_revision\" resource.labels.service_name=\"api\"",
                  "aggregation": {
                    "perSeriesAligner": "ALIGN_RATE"
                  }
                }
              }
            }]
          }
        }
      }
    ]
  }
}
EOF
```

#### 9.2 Configure Alerts

```bash
# Create alert policy for high error rate
gcloud alpha monitoring policies create \
  --notification-channels=YOUR_CHANNEL_ID \
  --display-name="High API Error Rate" \
  --condition-display-name="Error rate > 5%" \
  --condition-threshold-value=0.05 \
  --condition-threshold-duration=300s \
  --condition-expression='
    resource.type = "cloud_run_revision"
    AND resource.labels.service_name = "api"
    AND metric.type = "run.googleapis.com/request_count"
    AND metric.labels.response_code_class = "5xx"
  '
```

---

## Configuration Files

### Cloud Run Service YAML (api)

Save as `cloudrun-api.yaml`:

```yaml
apiVersion: serving.knative.dev/v1
kind: Service
metadata:
  name: api
  labels:
    cloud.googleapis.com/location: us-central1
spec:
  template:
    metadata:
      annotations:
        autoscaling.knative.dev/minScale: "0"
        autoscaling.knative.dev/maxScale: "10"
        run.googleapis.com/cloudsql-instances: laborforge-production:us-central1:laborforge-db
        run.googleapis.com/cpu-throttling: "false"
    spec:
      containerConcurrency: 80
      timeoutSeconds: 300
      serviceAccountName: laborforge-api@laborforge-production.iam.gserviceaccount.com
      containers:
      - image: us-central1-docker.pkg.dev/laborforge-production/laborforge/api:latest
        ports:
        - name: http1
          containerPort: 8000
        env:
        - name: ENVIRONMENT
          value: production
        - name: PYTHONUNBUFFERED
          value: "1"
        - name: REDIS_HOST
          value: "10.x.x.x"  # Memorystore IP
        - name: CHROMA_URL
          value: "http://10.x.x.x:8000"  # ChromaDB internal IP
        envFrom:
        - secretRef:
            name: database-url
        - secretRef:
            name: openai-api-key
        - secretRef:
            name: anthropic-api-key
        resources:
          limits:
            cpu: "2000m"
            memory: "4Gi"
          requests:
            cpu: "1000m"
            memory: "2Gi"
```

Deploy with:
```bash
gcloud run services replace cloudrun-api.yaml --region=us-central1
```

---

## Scaling Configuration

### Auto-Scaling Rules

```bash
# Update API service with advanced auto-scaling
gcloud run services update api \
  --region=us-central1 \
  --min-instances=1 \
  --max-instances=20 \
  --cpu-throttling \
  --memory=4Gi \
  --cpu=2 \
  --concurrency=80 \
  --timeout=300s
```

### Scaling Strategies

**Strategy 1: Always-On (Low Latency)**
```bash
--min-instances=2  # Always 2 instances warm
--max-instances=10
# Cost: ~$80-120/month base + usage
```

**Strategy 2: Scale-to-Zero (Cost Optimized)**
```bash
--min-instances=0  # Scale to zero when idle
--max-instances=10
# Cost: $0/month when idle + usage
# Cold start: 2-5 seconds
```

**Strategy 3: Hybrid (Balanced)**
```bash
--min-instances=1  # Keep 1 instance warm
--max-instances=15
# Cost: ~$40-60/month base + usage
# Minimal cold starts
```

---

## CI/CD Integration

### GitHub Actions Workflow

Save as `.github/workflows/deploy-gcp.yml`:

```yaml
name: Deploy to GCP Cloud Run

on:
  push:
    branches: [main]
  workflow_dispatch:

env:
  PROJECT_ID: laborforge-production
  REGION: us-central1
  SERVICE_NAME: api

jobs:
  deploy:
    runs-on: ubuntu-latest
    
    permissions:
      contents: read
      id-token: write

    steps:
      - name: Checkout code
        uses: actions/checkout@v4

      - name: Authenticate to Google Cloud
        uses: google-github-actions/auth@v2
        with:
          workload_identity_provider: ${{ secrets.WIF_PROVIDER }}
          service_account: ${{ secrets.WIF_SERVICE_ACCOUNT }}

      - name: Set up Cloud SDK
        uses: google-github-actions/setup-gcloud@v2

      - name: Configure Docker
        run: gcloud auth configure-docker us-central1-docker.pkg.dev

      - name: Build and Push API
        run: |
          docker build \
            -f docker/Dockerfile \
            -t us-central1-docker.pkg.dev/$PROJECT_ID/laborforge/api:$GITHUB_SHA \
            -t us-central1-docker.pkg.dev/$PROJECT_ID/laborforge/api:latest \
            .
          docker push us-central1-docker.pkg.dev/$PROJECT_ID/laborforge/api:$GITHUB_SHA
          docker push us-central1-docker.pkg.dev/$PROJECT_ID/laborforge/api:latest

      - name: Deploy to Cloud Run
        run: |
          gcloud run deploy api \
            --image=us-central1-docker.pkg.dev/$PROJECT_ID/laborforge/api:$GITHUB_SHA \
            --region=$REGION \
            --platform=managed

      - name: Run Database Migrations
        run: |
          gcloud run jobs execute db-migrate --region=$REGION --wait

      - name: Verify Deployment
        run: |
          URL=$(gcloud run services describe api --region=$REGION --format='value(status.url)')
          curl -f $URL/health || exit 1
```

---

## Monitoring & Observability

### Cloud Logging Queries

```sql
-- View API errors
resource.type="cloud_run_revision"
resource.labels.service_name="api"
severity>=ERROR

-- Slow requests (>1s)
resource.type="cloud_run_revision"
resource.labels.service_name="api"
httpRequest.latency>"1s"

-- LangGraph execution traces
resource.type="cloud_run_revision"
jsonPayload.logger="langgraph"
```

### Custom Metrics

Add to your Python code:

```python
from google.cloud import monitoring_v3

# Create metric client
client = monitoring_v3.MetricServiceClient()
project_name = f"projects/{PROJECT_ID}"

# Record custom metric
series = monitoring_v3.TimeSeries()
series.metric.type = "custom.googleapis.com/laborforge/conversation_duration"
point = monitoring_v3.Point()
point.value.double_value = duration_seconds
series.points = [point]

client.create_time_series(name=project_name, time_series=[series])
```

---

## Security Best Practices

### IAM Configuration

```bash
# Create service account for Cloud Run
gcloud iam service-accounts create laborforge-api \
  --display-name="LaborForge API Service Account"

# Grant necessary permissions
gcloud projects add-iam-policy-binding laborforge-production \
  --member="serviceAccount:laborforge-api@laborforge-production.iam.gserviceaccount.com" \
  --role="roles/cloudsql.client"

gcloud projects add-iam-policy-binding laborforge-production \
  --member="serviceAccount:laborforge-api@laborforge-production.iam.gserviceaccount.com" \
  --role="roles/secretmanager.secretAccessor"

gcloud projects add-iam-policy-binding laborforge-production \
  --member="serviceAccount:laborforge-api@laborforge-production.iam.gserviceaccount.com" \
  --role="roles/storage.objectAdmin"
```

### VPC Configuration (Optional but Recommended)

```bash
# Create VPC Connector for private networking
gcloud compute networks vpc-access connectors create laborforge-connector \
  --region=us-central1 \
  --subnet-project=laborforge-production \
  --subnet=default \
  --min-instances=2 \
  --max-instances=10

# Update Cloud Run to use VPC
gcloud run services update api \
  --region=us-central1 \
  --vpc-connector=laborforge-connector \
  --vpc-egress=private-ranges-only
```

---

## Backup & Disaster Recovery

### Automated Backups

```bash
# Cloud SQL backups (already enabled)
gcloud sql instances describe laborforge-db \
  --format='value(settings.backupConfiguration)'

# Create on-demand backup
gcloud sql backups create \
  --instance=laborforge-db \
  --description="Pre-deployment backup"

# Export to Cloud Storage
gcloud sql export sql laborforge-db \
  gs://laborforge-backups/manual-backup-$(date +%Y%m%d).sql \
  --database=app_db
```

### Restore Procedure

```bash
# Restore from backup
gcloud sql backups restore BACKUP_ID \
  --backup-instance=laborforge-db \
  --backup-id=BACKUP_ID

# Or import from Cloud Storage
gcloud sql import sql laborforge-db \
  gs://laborforge-backups/backup-file.sql \
  --database=app_db
```

---

## Performance Optimization

### Cloud CDN Configuration

```bash
# Enable Cloud CDN on backend service
gcloud compute backend-services update frontend-backend \
  --global \
  --enable-cdn \
  --cache-mode=CACHE_ALL_STATIC \
  --default-ttl=3600 \
  --max-ttl=86400
```

### Connection Pooling

Update your Python code:

```python
# Use SQLAlchemy connection pooling
from sqlalchemy.pool import NullPool

engine = create_engine(
    DATABASE_URL,
    poolclass=NullPool,  # Important for Cloud Run
    connect_args={
        "connect_timeout": 10,
        "options": "-c statement_timeout=30000"
    }
)
```

---

## Cost Management

### Budget Alerts

```bash
# Create budget
gcloud billing budgets create \
  --billing-account=BILLING_ACCOUNT_ID \
  --display-name="LaborForge Monthly Budget" \
  --budget-amount=500USD \
  --threshold-rule=percent=50 \
  --threshold-rule=percent=90 \
  --threshold-rule=percent=100
```

### Cost Optimization Tips

1. **Use Committed Use Discounts** for predictable workloads
2. **Enable Cloud CDN** to reduce egress costs
3. **Optimize Cold Starts** with larger memory allocations
4. **Use Cloud Scheduler** to warm instances during peak hours
5. **Monitor Metrics** to rightsize resource allocations

---

## Troubleshooting

### Common Issues

#### Cold Start Performance

```bash
# Increase CPU allocation
gcloud run services update api \
  --cpu=2 \
  --memory=4Gi \
  --cpu-boost  # Allocate extra CPU during startup
```

#### Cloud SQL Connection Issues

```bash
# Verify Cloud SQL connection
gcloud run services describe api \
  --region=us-central1 \
  --format='value(spec.template.metadata.annotations.run\.googleapis\.com/cloudsql-instances)'

# Test connection
gcloud sql connect laborforge-db --user=postgres
```

#### Out of Memory

```bash
# Check memory usage in logs
gcloud logging read '
  resource.type="cloud_run_revision"
  resource.labels.service_name="api"
  jsonPayload.message:"memory"
' --limit=50

# Increase memory
gcloud run services update api \
  --memory=8Gi
```

---

## Next Steps

### After Successful Deployment

1. **Configure Custom Domain**
2. **Set Up Monitoring Dashboards**
3. **Enable Cloud Armor** for DDoS protection
4. **Implement Rate Limiting**
5. **Set Up Alerting**
6. **Document Runbooks**
7. **Train Team on GCP Console**

### Migration from Railway

See [Migration Guide](../migration/railway-to-gcp.md) for step-by-step instructions.

---

## Support Resources

- **GCP Documentation**: https://cloud.google.com/run/docs
- **Cloud Run Pricing**: https://cloud.google.com/run/pricing
- **GCP Support**: https://cloud.google.com/support
- **Status Dashboard**: https://status.cloud.google.com

---

*GCP Cloud Run provides enterprise-grade infrastructure for LaborForge's complex AI platform with LangGraph, vector databases, and multi-provider LLM support.*
































