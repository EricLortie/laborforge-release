#!/bin/bash
# Install optional vector DB dependencies

echo "Installing optional vector DB dependencies..."

# Install vector DB dependencies
poetry install --only vector-db

echo "Vector DB dependencies installed successfully!"
echo ""
echo "Available features:"
echo "- PDF document processing (pypdf)"
echo "- Word document processing (python-docx)" 
echo "- Local embeddings (sentence-transformers)"
echo ""
echo "Note: If dependencies are not installed, the system will:"
echo "- Fall back to OpenAI embeddings for local models"
echo "- Show placeholder text for PDF/DOCX files"
echo "- Log warnings about missing dependencies" 