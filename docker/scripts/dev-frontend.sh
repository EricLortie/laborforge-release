#!/bin/sh

# Development script for frontend container
echo "🔧 Frontend Development Environment"

# Install dependencies if needed
echo "📦 Installing dependencies..."
npm install --legacy-peer-deps

# Start the development server
echo "🚀 Starting Vite development server..."
npm run dev -- --host 0.0.0.0 --port 3000 