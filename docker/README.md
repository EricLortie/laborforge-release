# Docker Development Guide (Docker-first)

LaborForge development runs through Docker Compose. Do not run `pip install`, `pytest`, `alembic`, or `npm install` on the host.

## Start / stop the dev stack

```bash
docker compose -f docker/docker-compose.dev.yml up -d
docker compose -f docker/docker-compose.dev.yml down
```

Rebuild containers (after dependency changes / Dockerfile changes):

```bash
docker compose -f docker/docker-compose.dev.yml up -d --build
```

## Useful container names

This repo uses the Compose project name `laborforge-dev`, so common containers are:

- `laborforge-dev-api-1`
- `laborforge-dev-frontend-1`
- `laborforge-dev-postgres-1`
- `laborforge-dev-redis-1`
- `laborforge-dev-nginx-1`
- `laborforge-dev-voice-1`
- `laborforge-dev-worker-1` (and `-2` if scaled)
- `laborforge-dev-celery-beat-1`
- `laborforge-dev-flower-1`
- MCP containers (many) with explicit names like `laborforge-dev-mcp-admin-1`

## Common operations (inside containers)

Backend (Python):

```bash
docker exec -it laborforge-dev-api-1 bash
docker exec -it laborforge-dev-api-1 alembic upgrade head
```

Frontend (Node):

```bash
docker exec -it laborforge-dev-frontend-1 sh
docker exec -it laborforge-dev-frontend-1 npm run build
```

Installing frontend dependencies (in-container):

```bash
docker exec -it laborforge-dev-frontend-1 npm install <package>
```

## Ports (dev)

From `docker/docker-compose.dev.yml`:

- `https://laborforge.localhost:8081` (Nginx TLS, main entry)
- `http://127.0.0.1:3000` (frontend dev server)
- `http://127.0.0.1:8000` (API, direct)
- `http://127.0.0.1:5555` (Flower, Celery UI)
- `127.0.0.1:15432` (Postgres)
- `127.0.0.1:6379` (Redis)

## Troubleshooting

- **Check logs**:

```bash
docker logs -f laborforge-dev-api-1
docker logs -f laborforge-dev-frontend-1
docker logs -f laborforge-dev-nginx-1
```

- **Frontend dependency mismatch**: run `npm install` inside `laborforge-dev-frontend-1`, then restart that container:

```bash
docker exec -it laborforge-dev-frontend-1 npm install
docker restart laborforge-dev-frontend-1
```