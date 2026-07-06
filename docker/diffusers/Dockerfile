# Dev-only Diffusers serving engine (second local image provider).
# CPU-first so it runs on the same box as the rest of the dev stack; swap the
# torch install for a CUDA wheel + add a GPU reservation in the compose overlay
# for usable throughput. NEVER part of the prod compose.
FROM python:3.11-slim

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends curl \
    && rm -rf /var/lib/apt/lists/*

# CPU torch from the dedicated wheel index keeps the image lean (no CUDA libs).
# For GPU: install the matching cuXXX wheel instead and reserve a device below.
RUN pip install --no-cache-dir torch==2.5.1 --index-url https://download.pytorch.org/whl/cpu

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app.py .

EXPOSE 8000
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8000"]
