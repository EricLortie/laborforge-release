#!/bin/bash

# Script to install dependencies in the frontend container
# Usage: ./install-deps.sh [package-name]

echo "📦 Installing dependencies in frontend container..."

if [ $# -eq 0 ]; then
    # Install all dependencies from package.json
    docker exec laborforge_frontend npm install --legacy-peer-deps
    echo "✅ All dependencies installed"
else
    # Install specific package
    docker exec laborforge_frontend npm install --legacy-peer-deps "$1"
    echo "✅ Package $1 installed"
fi

echo "🔄 Restarting frontend container..."
docker restart laborforge_frontend

echo "✅ Done! Frontend container restarted with new dependencies." 