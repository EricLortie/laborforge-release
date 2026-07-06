FROM python:3.11-alpine

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

WORKDIR /runner

# ops-runner needs:
# - git + ssh for repo pulls
# - curl for health checks
# - docker-cli + docker-cli-compose to run `docker compose ...` against the mounted docker.sock
RUN apk add --no-cache \
      ca-certificates \
      curl \
      git \
      openssh-client \
      docker-cli \
      docker-cli-compose

COPY docker/ops_runner/ops_runner.py /runner/ops_runner.py

EXPOSE 8099

CMD ["python", "/runner/ops_runner.py"]


