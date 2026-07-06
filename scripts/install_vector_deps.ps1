# Install optional vector DB dependencies

Write-Host "Installing optional vector DB dependencies..." -ForegroundColor Green

# Install vector DB dependencies
poetry install --only vector-db

Write-Host "Vector DB dependencies installed successfully!" -ForegroundColor Green
Write-Host ""
Write-Host "Available features:" -ForegroundColor Yellow
Write-Host "- PDF document processing (pypdf)"
Write-Host "- Word document processing (python-docx)" 
Write-Host "- Local embeddings (sentence-transformers)"
Write-Host ""
Write-Host "Note: If dependencies are not installed, the system will:" -ForegroundColor Cyan
Write-Host "- Fall back to OpenAI embeddings for local models"
Write-Host "- Show placeholder text for PDF/DOCX files"
Write-Host "- Log warnings about missing dependencies" 