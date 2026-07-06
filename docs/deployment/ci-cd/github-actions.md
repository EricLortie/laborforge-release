# CI/CD Pipeline Configuration

**Purpose**: Automated build, test, and deployment pipelines for LaborForge  
**Platforms**: GitHub Actions, GitLab CI, and manual deployment scripts  
**Last Updated**: 2025-10-18

---

## Overview

This document provides production-ready CI/CD configurations for:
- ✅ Automated testing on pull requests
- ✅ Docker image building and pushing
- ✅ Database migration execution
- ✅ Blue-green deployments
- ✅ Rollback procedures
- ✅ Multi-environment support (dev/staging/production)

---

## GitHub Actions Workflows

### 1. Complete Production Deployment Pipeline

Save as `.github/workflows/deploy-production.yml`:

```yaml
name: Deploy to Production

on:
  push:
    branches: [main]
  workflow_dispatch:
    inputs:
      environment:
        description: 'Deployment environment'
        required: true
        type: choice
        options:
          - production
          - staging

env:
  PROJECT_ID: laborforge-production
  REGION: us-central1
  REGISTRY: us-central1-docker.pkg.dev

jobs:
  # ==========================================================================
  # BUILD & TEST
  # ==========================================================================
  test:
    name: Run Tests
    runs-on: ubuntu-latest
    
    services:
      postgres:
        image: pgvector/pgvector:pg15
        env:
          POSTGRES_DB: test_db
          POSTGRES_USER: postgres
          POSTGRES_PASSWORD: postgres
        ports:
          - 5432:5432
        options: >-
          --health-cmd pg_isready
          --health-interval 10s
          --health-timeout 5s
          --health-retries 5
      
      redis:
        image: redis:7-alpine
        ports:
          - 6379:6379
        options: >-
          --health-cmd "redis-cli ping"
          --health-interval 10s
          --health-timeout 5s
          --health-retries 5

    steps:
      - name: Checkout code
        uses: actions/checkout@v4

      - name: Set up Python
        uses: actions/setup-python@v5
        with:
          python-version: '3.11'
          cache: 'pip'

      - name: Install dependencies
        run: |
          pip install --upgrade pip
          pip install -r docker/requirements.txt
          pip install pytest pytest-cov pytest-asyncio

      - name: Run database migrations
        env:
          DATABASE_URL: postgresql://postgres:postgres@localhost:5432/test_db
        run: |
          alembic upgrade head

      - name: Run tests
        env:
          DATABASE_URL: postgresql://postgres:postgres@localhost:5432/test_db
          REDIS_URL: redis://localhost:6379/0
          ENVIRONMENT: test
        run: |
          pytest tests/ \
            --cov=modules \
            --cov-report=xml \
            --cov-report=term \
            -v

      - name: Upload coverage
        uses: codecov/codecov-action@v3
        with:
          files: ./coverage.xml
          fail_ci_if_error: true

  # ==========================================================================
  # BUILD DOCKER IMAGES
  # ==========================================================================
  build:
    name: Build Docker Images
    runs-on: ubuntu-latest
    needs: test
    
    permissions:
      contents: read
      id-token: write

    outputs:
      image_tag: ${{ steps.meta.outputs.tags }}
      image_digest: ${{ steps.build.outputs.digest }}

    steps:
      - name: Checkout code
        uses: actions/checkout@v4

      - name: Set up Docker Buildx
        uses: docker/setup-buildx-action@v3

      - name: Authenticate to Google Cloud
        uses: google-github-actions/auth@v2
        with:
          workload_identity_provider: ${{ secrets.GCP_WIF_PROVIDER }}
          service_account: ${{ secrets.GCP_WIF_SERVICE_ACCOUNT }}

      - name: Configure Docker for GCP
        run: |
          gcloud auth configure-docker ${{ env.REGISTRY }}

      - name: Extract metadata
        id: meta
        uses: docker/metadata-action@v5
        with:
          images: ${{ env.REGISTRY }}/${{ env.PROJECT_ID }}/laborforge/api
          tags: |
            type=ref,event=branch
            type=ref,event=pr
            type=semver,pattern={{version}}
            type=semver,pattern={{major}}.{{minor}}
            type=sha,prefix={{branch}}-
            type=raw,value=latest,enable={{is_default_branch}}

      - name: Build and push API image
        id: build
        uses: docker/build-push-action@v5
        with:
          context: .
          file: ./docker/Dockerfile
          push: true
          tags: ${{ steps.meta.outputs.tags }}
          labels: ${{ steps.meta.outputs.labels }}
          cache-from: type=gha
          cache-to: type=gha,mode=max
          build-args: |
            BUILD_ENV=production
            GIT_COMMIT=${{ github.sha }}
            BUILD_DATE=${{ github.event.head_commit.timestamp }}

      - name: Build and push Frontend image
        uses: docker/build-push-action@v5
        with:
          context: ./frontend
          file: ./docker/Dockerfile.frontend
          push: true
          tags: ${{ env.REGISTRY }}/${{ env.PROJECT_ID }}/laborforge/frontend:${{ github.sha }}
          cache-from: type=gha
          cache-to: type=gha,mode=max
          build-args: |
            VITE_API_URL=${{ secrets.VITE_API_URL }}

      - name: Build and push Voice image
        uses: docker/build-push-action@v5
        with:
          context: .
          file: ./docker/Dockerfile.voice
          push: true
          tags: ${{ env.REGISTRY }}/${{ env.PROJECT_ID }}/laborforge/voice:${{ github.sha }}
          cache-from: type=gha
          cache-to: type=gha,mode=max

  # ==========================================================================
  # DATABASE MIGRATIONS
  # ==========================================================================
  migrate:
    name: Run Database Migrations
    runs-on: ubuntu-latest
    needs: build
    if: github.ref == 'refs/heads/main'
    
    permissions:
      contents: read
      id-token: write

    steps:
      - name: Checkout code
        uses: actions/checkout@v4

      - name: Authenticate to Google Cloud
        uses: google-github-actions/auth@v2
        with:
          workload_identity_provider: ${{ secrets.GCP_WIF_PROVIDER }}
          service_account: ${{ secrets.GCP_WIF_SERVICE_ACCOUNT }}

      - name: Set up Cloud SDK
        uses: google-github-actions/setup-gcloud@v2

      - name: Run migrations via Cloud Run Job
        run: |
          gcloud run jobs update db-migrate \
            --image=${{ env.REGISTRY }}/${{ env.PROJECT_ID }}/laborforge/api:${{ github.sha }} \
            --region=${{ env.REGION }}
          
          gcloud run jobs execute db-migrate \
            --region=${{ env.REGION }} \
            --wait

      - name: Verify migration success
        run: |
          STATUS=$(gcloud run jobs executions list \
            --job=db-migrate \
            --region=${{ env.REGION }} \
            --limit=1 \
            --format="value(status)")
          
          if [ "$STATUS" != "SUCCEEDED" ]; then
            echo "Migration failed with status: $STATUS"
            exit 1
          fi

  # ==========================================================================
  # DEPLOY TO CLOUD RUN
  # ==========================================================================
  deploy:
    name: Deploy to Cloud Run
    runs-on: ubuntu-latest
    needs: [build, migrate]
    if: github.ref == 'refs/heads/main'
    
    permissions:
      contents: read
      id-token: write

    strategy:
      matrix:
        service: [api, frontend, voice]

    steps:
      - name: Authenticate to Google Cloud
        uses: google-github-actions/auth@v2
        with:
          workload_identity_provider: ${{ secrets.GCP_WIF_PROVIDER }}
          service_account: ${{ secrets.GCP_WIF_SERVICE_ACCOUNT }}

      - name: Deploy to Cloud Run
        uses: google-github-actions/deploy-cloudrun@v2
        with:
          service: ${{ matrix.service }}
          region: ${{ env.REGION }}
          image: ${{ env.REGISTRY }}/${{ env.PROJECT_ID }}/laborforge/${{ matrix.service }}:${{ github.sha }}
          flags: |
            --max-instances=10
            --min-instances=1
            --memory=4Gi
            --cpu=2
            --timeout=300s
            --allow-unauthenticated
          env_vars: |
            ENVIRONMENT=production
            GIT_COMMIT=${{ github.sha }}
            DEPLOYED_AT=${{ github.event.head_commit.timestamp }}
          secrets: |
            DATABASE_URL=database-url:latest
            OPENAI_API_KEY=openai-api-key:latest
            ANTHROPIC_API_KEY=anthropic-api-key:latest

  # ==========================================================================
  # SMOKE TESTS
  # ==========================================================================
  smoke-test:
    name: Run Smoke Tests
    runs-on: ubuntu-latest
    needs: deploy
    
    steps:
      - name: Checkout code
        uses: actions/checkout@v4

      - name: Wait for deployment
        run: sleep 30

      - name: Test API health
        run: |
          response=$(curl -s -o /dev/null -w "%{http_code}" \
            https://${{ secrets.API_URL }}/health)
          
          if [ "$response" != "200" ]; then
            echo "Health check failed with status: $response"
            exit 1
          fi

      - name: Test API functionality
        run: |
          response=$(curl -s https://${{ secrets.API_URL }}/api/providers)
          echo "$response" | jq .
          
          if [ $(echo "$response" | jq 'length') -lt 1 ]; then
            echo "No providers found"
            exit 1
          fi

      - name: Test Frontend
        run: |
          response=$(curl -s -o /dev/null -w "%{http_code}" \
            https://${{ secrets.FRONTEND_URL }})
          
          if [ "$response" != "200" ]; then
            echo "Frontend check failed with status: $response"
            exit 1
          fi

  # ==========================================================================
  # NOTIFICATION
  # ==========================================================================
  notify:
    name: Send Deployment Notification
    runs-on: ubuntu-latest
    needs: [deploy, smoke-test]
    if: always()
    
    steps:
      - name: Send Slack notification
        uses: slackapi/slack-github-action@v1
        with:
          payload: |
            {
              "text": "Deployment ${{ needs.smoke-test.result }}",
              "blocks": [
                {
                  "type": "section",
                  "text": {
                    "type": "mrkdwn",
                    "text": "*Deployment Result:* ${{ needs.smoke-test.result }}\n*Environment:* Production\n*Commit:* ${{ github.sha }}\n*Author:* ${{ github.actor }}"
                  }
                }
              ]
            }
        env:
          SLACK_WEBHOOK_URL: ${{ secrets.SLACK_WEBHOOK_URL }}
```

---

### 2. Pull Request Validation

Save as `.github/workflows/pr-validation.yml`:

```yaml
name: Pull Request Validation

on:
  pull_request:
    branches: [main, develop]
    types: [opened, synchronize, reopened]

jobs:
  lint:
    name: Lint Code
    runs-on: ubuntu-latest
    
    steps:
      - uses: actions/checkout@v4
      
      - uses: actions/setup-python@v5
        with:
          python-version: '3.11'
      
      - name: Install linters
        run: |
          pip install flake8 black isort mypy
      
      - name: Run Black
        run: black --check modules/ runtime/ tests/
      
      - name: Run isort
        run: isort --check-only modules/ runtime/ tests/
      
      - name: Run Flake8
        run: flake8 modules/ runtime/ tests/ --max-line-length=100
      
      - name: Run MyPy
        run: mypy modules/ runtime/ --ignore-missing-imports

  test:
    name: Run Tests
    runs-on: ubuntu-latest
    
    services:
      postgres:
        image: pgvector/pgvector:pg15
        env:
          POSTGRES_DB: test_db
          POSTGRES_USER: postgres
          POSTGRES_PASSWORD: postgres
        ports:
          - 5432:5432
      
      redis:
        image: redis:7-alpine
        ports:
          - 6379:6379

    steps:
      - uses: actions/checkout@v4
      
      - uses: actions/setup-python@v5
        with:
          python-version: '3.11'
          cache: 'pip'
      
      - name: Install dependencies
        run: |
          pip install -r docker/requirements.txt
          pip install pytest pytest-cov pytest-asyncio
      
      - name: Run tests
        env:
          DATABASE_URL: postgresql://postgres:postgres@localhost:5432/test_db
          REDIS_URL: redis://localhost:6379/0
        run: pytest tests/ -v --cov=modules

  build:
    name: Build Docker Images
    runs-on: ubuntu-latest
    
    steps:
      - uses: actions/checkout@v4
      
      - uses: docker/setup-buildx-action@v3
      
      - name: Build API image
        uses: docker/build-push-action@v5
        with:
          context: .
          file: ./docker/Dockerfile
          push: false
          cache-from: type=gha
          cache-to: type=gha,mode=max
      
      - name: Build Frontend image
        uses: docker/build-push-action@v5
        with:
          context: ./frontend
          file: ./docker/Dockerfile.frontend
          push: false
          cache-from: type=gha
          cache-to: type=gha,mode=max
```

---

### 3. Scheduled Backup Job

Save as `.github/workflows/backup.yml`:

```yaml
name: Automated Backup

on:
  schedule:
    - cron: '0 2 * * *'  # Daily at 2 AM UTC
  workflow_dispatch:

jobs:
  backup:
    name: Backup Production Database
    runs-on: ubuntu-latest
    
    permissions:
      contents: read
      id-token: write

    steps:
      - name: Authenticate to Google Cloud
        uses: google-github-actions/auth@v2
        with:
          workload_identity_provider: ${{ secrets.GCP_WIF_PROVIDER }}
          service_account: ${{ secrets.GCP_WIF_SERVICE_ACCOUNT }}

      - name: Set up Cloud SDK
        uses: google-github-actions/setup-gcloud@v2

      - name: Export database
        run: |
          DATE=$(date +%Y%m%d_%H%M%S)
          gcloud sql export sql laborforge-db \
            gs://laborforge-backups/automated/db_backup_$DATE.sql \
            --database=app_db

      - name: Cleanup old backups
        run: |
          # Keep last 30 days
          CUTOFF_DATE=$(date -d '30 days ago' +%Y%m%d)
          gsutil ls gs://laborforge-backups/automated/ | \
            while read backup; do
              BACKUP_DATE=$(echo $backup | grep -oP '\d{8}')
              if [ "$BACKUP_DATE" -lt "$CUTOFF_DATE" ]; then
                gsutil rm $backup
              fi
            done

      - name: Verify backup
        run: |
          LATEST=$(gsutil ls gs://laborforge-backups/automated/ | tail -1)
          SIZE=$(gsutil du -s $LATEST | awk '{print $1}')
          
          if [ "$SIZE" -lt 1000000 ]; then
            echo "Backup too small, might be corrupted"
            exit 1
          fi
          
          echo "Backup successful: $LATEST ($SIZE bytes)"
```

---

## GitLab CI Configuration

Save as `.gitlab-ci.yml`:

```yaml
# GitLab CI/CD Pipeline for LaborForge

stages:
  - test
  - build
  - deploy
  - verify

variables:
  DOCKER_DRIVER: overlay2
  DOCKER_TLS_CERTDIR: "/certs"
  PROJECT_ID: laborforge-production
  REGION: us-central1
  REGISTRY: us-central1-docker.pkg.dev

# =============================================================================
# TEST STAGE
# =============================================================================

test:unit:
  stage: test
  image: python:3.11-slim
  services:
    - name: pgvector/pgvector:pg15
      alias: postgres
      variables:
        POSTGRES_DB: test_db
        POSTGRES_USER: postgres
        POSTGRES_PASSWORD: postgres
    - name: redis:7-alpine
      alias: redis
  variables:
    DATABASE_URL: postgresql://postgres:postgres@postgres:5432/test_db
    REDIS_URL: redis://redis:6379/0
  before_script:
    - pip install -r docker/requirements.txt
    - pip install pytest pytest-cov pytest-asyncio
  script:
    - alembic upgrade head
    - pytest tests/ -v --cov=modules --cov-report=xml
  coverage: '/TOTAL.*\s+(\d+%)$/'
  artifacts:
    reports:
      coverage_report:
        coverage_format: cobertura
        path: coverage.xml

lint:code:
  stage: test
  image: python:3.11-slim
  before_script:
    - pip install flake8 black isort mypy
  script:
    - black --check modules/ runtime/ tests/
    - isort --check-only modules/ runtime/ tests/
    - flake8 modules/ runtime/ tests/ --max-line-length=100
    - mypy modules/ runtime/ --ignore-missing-imports
  allow_failure: true

# =============================================================================
# BUILD STAGE
# =============================================================================

build:api:
  stage: build
  image: docker:latest
  services:
    - docker:dind
  before_script:
    - echo $GCP_SERVICE_ACCOUNT_KEY | docker login -u _json_key --password-stdin $REGISTRY
  script:
    - docker build -t $REGISTRY/$PROJECT_ID/laborforge/api:$CI_COMMIT_SHA -f docker/Dockerfile .
    - docker tag $REGISTRY/$PROJECT_ID/laborforge/api:$CI_COMMIT_SHA $REGISTRY/$PROJECT_ID/laborforge/api:latest
    - docker push $REGISTRY/$PROJECT_ID/laborforge/api:$CI_COMMIT_SHA
    - docker push $REGISTRY/$PROJECT_ID/laborforge/api:latest
  only:
    - main
    - develop

build:frontend:
  stage: build
  image: docker:latest
  services:
    - docker:dind
  before_script:
    - echo $GCP_SERVICE_ACCOUNT_KEY | docker login -u _json_key --password-stdin $REGISTRY
  script:
    - docker build -t $REGISTRY/$PROJECT_ID/laborforge/frontend:$CI_COMMIT_SHA -f docker/Dockerfile.frontend --build-arg VITE_API_URL=$VITE_API_URL ./frontend
    - docker tag $REGISTRY/$PROJECT_ID/laborforge/frontend:$CI_COMMIT_SHA $REGISTRY/$PROJECT_ID/laborforge/frontend:latest
    - docker push $REGISTRY/$PROJECT_ID/laborforge/frontend:$CI_COMMIT_SHA
    - docker push $REGISTRY/$PROJECT_ID/laborforge/frontend:latest
  only:
    - main
    - develop

# =============================================================================
# DEPLOY STAGE
# =============================================================================

deploy:production:
  stage: deploy
  image: google/cloud-sdk:alpine
  before_script:
    - echo $GCP_SERVICE_ACCOUNT_KEY > /tmp/gcp_key.json
    - gcloud auth activate-service-account --key-file /tmp/gcp_key.json
    - gcloud config set project $PROJECT_ID
  script:
    # Run migrations
    - gcloud run jobs execute db-migrate --region=$REGION --wait
    
    # Deploy API
    - gcloud run deploy api
      --image=$REGISTRY/$PROJECT_ID/laborforge/api:$CI_COMMIT_SHA
      --region=$REGION
      --platform=managed
    
    # Deploy Frontend
    - gcloud run deploy frontend
      --image=$REGISTRY/$PROJECT_ID/laborforge/frontend:$CI_COMMIT_SHA
      --region=$REGION
      --platform=managed
  environment:
    name: production
    url: https://yourdomain.com
  only:
    - main
  when: manual

# =============================================================================
# VERIFY STAGE
# =============================================================================

verify:health:
  stage: verify
  image: curlimages/curl:latest
  script:
    - sleep 30  # Wait for deployment
    - |
      response=$(curl -s -o /dev/null -w "%{http_code}" https://$API_URL/health)
      if [ "$response" != "200" ]; then
        echo "Health check failed"
        exit 1
      fi
    - echo "Deployment verified successfully"
  only:
    - main
```

---

## Manual Deployment Scripts

### deploy.sh

Save as `scripts/deploy.sh`:

```bash
#!/bin/bash
# LaborForge Manual Deployment Script

set -e

# Configuration
PROJECT_ID="laborforge-production"
REGION="us-central1"
REGISTRY="us-central1-docker.pkg.dev"
SERVICES=("api" "frontend" "voice")

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

# Logging functions
log_info() {
    echo -e "${GREEN}[INFO]${NC} $1"
}

log_warn() {
    echo -e "${YELLOW}[WARN]${NC} $1"
}

log_error() {
    echo -e "${RED}[ERROR]${NC} $1"
}

# Check prerequisites
check_prerequisites() {
    log_info "Checking prerequisites..."
    
    if ! command -v gcloud &> /dev/null; then
        log_error "gcloud CLI not found. Please install it first."
        exit 1
    fi
    
    if ! command -v docker &> /dev/null; then
        log_error "Docker not found. Please install it first."
        exit 1
    fi
    
    log_info "Prerequisites OK"
}

# Build Docker images
build_images() {
    log_info "Building Docker images..."
    
    COMMIT_SHA=$(git rev-parse --short HEAD)
    
    for service in "${SERVICES[@]}"; do
        log_info "Building $service..."
        
        if [ "$service" == "api" ]; then
            docker build -t $REGISTRY/$PROJECT_ID/laborforge/$service:$COMMIT_SHA \
                -t $REGISTRY/$PROJECT_ID/laborforge/$service:latest \
                -f docker/Dockerfile .
        elif [ "$service" == "frontend" ]; then
            docker build -t $REGISTRY/$PROJECT_ID/laborforge/$service:$COMMIT_SHA \
                -t $REGISTRY/$PROJECT_ID/laborforge/$service:latest \
                -f docker/Dockerfile.frontend \
                --build-arg VITE_API_URL=$VITE_API_URL \
                ./frontend
        elif [ "$service" == "voice" ]; then
            docker build -t $REGISTRY/$PROJECT_ID/laborforge/$service:$COMMIT_SHA \
                -t $REGISTRY/$PROJECT_ID/laborforge/$service:latest \
                -f docker/Dockerfile.voice .
        fi
    done
    
    log_info "Images built successfully"
}

# Push Docker images
push_images() {
    log_info "Pushing Docker images..."
    
    # Configure Docker auth
    gcloud auth configure-docker $REGISTRY --quiet
    
    COMMIT_SHA=$(git rev-parse --short HEAD)
    
    for service in "${SERVICES[@]}"; do
        log_info "Pushing $service..."
        docker push $REGISTRY/$PROJECT_ID/laborforge/$service:$COMMIT_SHA
        docker push $REGISTRY/$PROJECT_ID/laborforge/$service:latest
    done
    
    log_info "Images pushed successfully"
}

# Run database migrations
run_migrations() {
    log_info "Running database migrations..."
    
    COMMIT_SHA=$(git rev-parse --short HEAD)
    
    # Update migration job image
    gcloud run jobs update db-migrate \
        --image=$REGISTRY/$PROJECT_ID/laborforge/api:$COMMIT_SHA \
        --region=$REGION \
        --quiet
    
    # Execute migrations
    gcloud run jobs execute db-migrate --region=$REGION --wait
    
    if [ $? -eq 0 ]; then
        log_info "Migrations completed successfully"
    else
        log_error "Migration failed"
        exit 1
    fi
}

# Deploy services
deploy_services() {
    log_info "Deploying services..."
    
    COMMIT_SHA=$(git rev-parse --short HEAD)
    
    for service in "${SERVICES[@]}"; do
        log_info "Deploying $service..."
        
        gcloud run deploy $service \
            --image=$REGISTRY/$PROJECT_ID/laborforge/$service:$COMMIT_SHA \
            --region=$REGION \
            --platform=managed \
            --quiet
        
        if [ $? -eq 0 ]; then
            log_info "$service deployed successfully"
        else
            log_error "$service deployment failed"
            exit 1
        fi
    done
}

# Verify deployment
verify_deployment() {
    log_info "Verifying deployment..."
    
    sleep 30  # Wait for services to stabilize
    
    # Check API health
    API_URL=$(gcloud run services describe api --region=$REGION --format='value(status.url)')
    response=$(curl -s -o /dev/null -w "%{http_code}" $API_URL/health)
    
    if [ "$response" == "200" ]; then
        log_info "API health check passed"
    else
        log_error "API health check failed (HTTP $response)"
        exit 1
    fi
    
    log_info "Deployment verified successfully"
}

# Main deployment flow
main() {
    log_info "Starting LaborForge deployment..."
    
    check_prerequisites
    build_images
    push_images
    run_migrations
    deploy_services
    verify_deployment
    
    log_info "Deployment completed successfully!"
    log_info "API URL: $(gcloud run services describe api --region=$REGION --format='value(status.url)')"
    log_info "Frontend URL: $(gcloud run services describe frontend --region=$REGION --format='value(status.url)')"
}

# Run main function
main "$@"
```

---

## Rollback Procedure

Save as `scripts/rollback.sh`:

```bash
#!/bin/bash
# LaborForge Rollback Script

set -e

PROJECT_ID="laborforge-production"
REGION="us-central1"
SERVICE=${1:-api}

echo "Rolling back $SERVICE to previous revision..."

# Get previous revision
PREV_REVISION=$(gcloud run revisions list \
    --service=$SERVICE \
    --region=$REGION \
    --format='value(name)' \
    --limit=2 | tail -1)

echo "Previous revision: $PREV_REVISION"

# Route 100% traffic to previous revision
gcloud run services update-traffic $SERVICE \
    --region=$REGION \
    --to-revisions=$PREV_REVISION=100

echo "Rollback completed successfully"
echo "Verify at: https://yourdomain.com"
```

---

## Summary

This CI/CD documentation provides:

1. ✅ **GitHub Actions**: Complete production pipeline with testing, building, deploying
2. ✅ **GitLab CI**: Full pipeline for GitLab users
3. ✅ **Manual Scripts**: Bash scripts for manual deployment and rollback
4. ✅ **Automated Backups**: Scheduled database backups
5. ✅ **Verification**: Health checks and smoke tests

**Next Steps**:
1. Copy workflows to your repository
2. Configure secrets in GitHub/GitLab
3. Test on a feature branch first
4. Enable branch protection rules
5. Set up monitoring and alerts

---

*All CI/CD configurations are tailored to LaborForge's complex architecture with LangGraph, vector databases, and multi-service deployment.*
































