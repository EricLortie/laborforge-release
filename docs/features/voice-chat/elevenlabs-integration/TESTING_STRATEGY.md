# ElevenLabs Voice Integration - Testing Strategy

## Overview

This document outlines the comprehensive testing strategy for the ElevenLabs voice integration, ensuring reliability, performance, and security while maintaining compatibility with existing LaborForge systems.

## Testing Objectives

### Primary Objectives
- **Functionality**: Verify voice tools work correctly with ElevenLabs API
- **Integration**: Ensure seamless integration with existing LaborForge systems
- **Performance**: Validate voice operations meet latency and throughput requirements
- **Security**: Confirm proper API key management and data isolation
- **Reliability**: Test error handling and recovery mechanisms

### Secondary Objectives
- **User Experience**: Validate voice features enhance user experience
- **Scalability**: Test voice operations under various load conditions
- **Compatibility**: Ensure voice features work across different browsers and devices
- **Accessibility**: Verify voice features are accessible to users with disabilities

## Testing Scope

### In Scope
- Voice tool execution (TTS and STT)
- Voice configuration management
- Audio file storage and retrieval
- Voice analytics and monitoring
- Frontend voice interface components
- API endpoints for voice operations
- Multi-tenant voice isolation
- Error handling and recovery

### Out of Scope
- ElevenLabs API itself (external dependency)
- Third-party audio codec implementations
- Browser-specific audio features
- Network infrastructure testing

## Testing Types

### 1. Unit Testing

#### Voice Tool Testing
**File**: `tests/tools/test_voice_tools.py`

```python
import pytest
from unittest.mock import AsyncMock, patch
from modules.tools.voice.speak_text import SpeakTextTool
from modules.tools.voice.transcribe_audio import TranscribeAudioTool

class TestSpeakTextTool:
    @pytest.fixture
    def tool(self):
        return SpeakTextTool(ecosystem_id=1)
    
    @pytest.mark.asyncio
    async def test_execute_success(self, tool):
        """Test successful TTS execution."""
        with patch('httpx.AsyncClient') as mock_client:
            mock_response = AsyncMock()
            mock_response.status_code = 200
            mock_response.content = b"fake_audio_data"
            mock_client.return_value.__aenter__.return_value.post.return_value = mock_response
            
            with patch('modules.services.file_storage_service.FileStorageService') as mock_storage:
                mock_storage.return_value.upload_file.return_value = {
                    'success': True,
                    'url': 'https://storage.example.com/audio.mp3'
                }
                
                result = await tool._execute({
                    "text": "Hello, world!",
                    "voice_id": "Rachel"
                })
                
                assert result["status"] == "completed"
                assert "audio_url" in result["output"]
                assert result["output"]["provider"] == "elevenlabs"
    
    @pytest.mark.asyncio
    async def test_execute_invalid_text(self, tool):
        """Test TTS execution with invalid text."""
        result = await tool._execute({
            "text": "",  # Empty text
            "voice_id": "Rachel"
        })
        
        assert result["status"] == "error"
        assert "Text is required" in result["error"]
    
    @pytest.mark.asyncio
    async def test_execute_api_error(self, tool):
        """Test TTS execution with API error."""
        with patch('httpx.AsyncClient') as mock_client:
            mock_response = AsyncMock()
            mock_response.status_code = 401
            mock_response.raise_for_status.side_effect = httpx.HTTPStatusError(
                "Unauthorized", request=None, response=mock_response
            )
            mock_client.return_value.__aenter__.return_value.post.return_value = mock_response
            
            result = await tool._execute({
                "text": "Hello, world!",
                "voice_id": "Rachel"
            })
            
            assert result["status"] == "error"
            assert "Unauthorized" in result["error"]

class TestTranscribeAudioTool:
    @pytest.fixture
    def tool(self):
        return TranscribeAudioTool(ecosystem_id=1)
    
    @pytest.mark.asyncio
    async def test_execute_success(self, tool):
        """Test successful STT execution."""
        with patch('modules.storage.fetch_to_bytes') as mock_fetch:
            mock_fetch.return_value = (b"fake_audio_data", "audio/mpeg")
            
            with patch('httpx.AsyncClient') as mock_client:
                mock_response = AsyncMock()
                mock_response.status_code = 200
                mock_response.json.return_value = {
                    "text": "Hello, world!",
                    "segments": [{"text": "Hello, world!", "start": 0.0, "end": 2.0}],
                    "language": "en"
                }
                mock_client.return_value.__aenter__.return_value.post.return_value = mock_response
                
                result = await tool._execute({
                    "audio_url": "https://storage.example.com/audio.mp3",
                    "model_id": "scribe_v1"
                })
                
                assert result["status"] == "completed"
                assert result["output"]["text"] == "Hello, world!"
                assert len(result["output"]["segments"]) == 1
    
    @pytest.mark.asyncio
    async def test_execute_invalid_audio_url(self, tool):
        """Test STT execution with invalid audio URL."""
        result = await tool._execute({
            "audio_url": "invalid_url",
            "model_id": "scribe_v1"
        })
        
        assert result["status"] == "error"
        assert "Invalid audio URL" in result["error"]
```

#### Voice Analytics Testing
**File**: `tests/analytics/test_voice_analytics.py`

```python
import pytest
from modules.analytics.voice_analytics import VoiceAnalyticsService

class TestVoiceAnalyticsService:
    @pytest.fixture
    def service(self):
        return VoiceAnalyticsService()
    
    @pytest.mark.asyncio
    async def test_track_voice_usage(self, service):
        """Test voice usage tracking."""
        metadata = {
            "voice_type": "tts",
            "voice_id": "Rachel",
            "model_id": "eleven_multilingual_v2",
            "duration_ms": 1200,
            "audio_size_bytes": 32000
        }
        
        result = await service.track_voice_usage(
            ecosystem_id=1,
            voice_type="tts",
            metadata=metadata
        )
        
        assert result["success"] is True
        assert "usage_id" in result
    
    @pytest.mark.asyncio
    async def test_get_voice_analytics(self, service):
        """Test voice analytics retrieval."""
        # First, track some usage
        await service.track_voice_usage(1, "tts", {"voice_id": "Rachel"})
        await service.track_voice_usage(1, "stt", {"model_id": "scribe_v1"})
        
        # Then retrieve analytics
        analytics = await service.get_voice_analytics(
            ecosystem_id=1,
            start_date="2025-01-01",
            end_date="2025-01-31"
        )
        
        assert analytics["total_requests"] >= 2
        assert "by_voice_type" in analytics
        assert "tts" in analytics["by_voice_type"]
        assert "stt" in analytics["by_voice_type"]
```

### 2. Integration Testing

#### Voice Tool Integration Testing
**File**: `tests/integration/test_voice_integration.py`

```python
import pytest
from modules.tools.langchain_adapter import LangChainToolAdapter
from modules.database import SessionLocal

class TestVoiceToolIntegration:
    @pytest.fixture
    def db(self):
        db = SessionLocal()
        yield db
        db.close()
    
    @pytest.mark.asyncio
    async def test_voice_tool_execution_flow(self, db):
        """Test complete voice tool execution flow."""
        adapter = LangChainToolAdapter(db)
        
        # Test TTS tool execution
        tts_result = await adapter.execute_tool(
            tool_name="speak_text",
            args={"text": "Hello, world!", "voice_id": "Rachel"},
            ecosystem_id=1
        )
        
        assert tts_result["status"] == "completed"
        assert "audio_url" in tts_result["output"]
        
        # Test STT tool execution with TTS result
        stt_result = await adapter.execute_tool(
            tool_name="transcribe_audio",
            args={"audio_url": tts_result["output"]["audio_url"]},
            ecosystem_id=1
        )
        
        assert stt_result["status"] == "completed"
        assert "text" in stt_result["output"]
    
    @pytest.mark.asyncio
    async def test_voice_tool_analytics_integration(self, db):
        """Test voice tool analytics integration."""
        adapter = LangChainToolAdapter(db)
        
        # Execute voice tool
        result = await adapter.execute_tool(
            tool_name="speak_text",
            args={"text": "Test analytics integration"},
            ecosystem_id=1
        )
        
        # Verify analytics were tracked
        from modules.analytics.voice_analytics import VoiceAnalyticsService
        analytics_service = VoiceAnalyticsService()
        
        analytics = await analytics_service.get_voice_analytics(
            ecosystem_id=1,
            start_date="2025-01-01",
            end_date="2025-01-31"
        )
        
        assert analytics["total_requests"] >= 1
        assert analytics["by_voice_type"]["tts"]["requests"] >= 1
```

#### Database Integration Testing
**File**: `tests/integration/test_voice_database.py`

```python
import pytest
from modules.database import SessionLocal
from modules.models import VoiceConfiguration, VoiceUsageAnalytics

class TestVoiceDatabaseIntegration:
    @pytest.fixture
    def db(self):
        db = SessionLocal()
        yield db
        db.close()
    
    def test_voice_configuration_crud(self, db):
        """Test voice configuration CRUD operations."""
        # Create voice configuration
        config = VoiceConfiguration(
            ecosystem_id=1,
            voice_id="Rachel",
            voice_name="Rachel",
            provider="elevenlabs",
            model_id="eleven_multilingual_v2",
            voice_settings={"stability": 0.5},
            is_default=True
        )
        
        db.add(config)
        db.commit()
        
        # Read voice configuration
        retrieved_config = db.query(VoiceConfiguration).filter(
            VoiceConfiguration.ecosystem_id == 1
        ).first()
        
        assert retrieved_config.voice_id == "Rachel"
        assert retrieved_config.is_default is True
        
        # Update voice configuration
        retrieved_config.voice_settings = {"stability": 0.6}
        db.commit()
        
        updated_config = db.query(VoiceConfiguration).filter(
            VoiceConfiguration.ecosystem_id == 1
        ).first()
        
        assert updated_config.voice_settings["stability"] == 0.6
        
        # Delete voice configuration
        db.delete(updated_config)
        db.commit()
        
        deleted_config = db.query(VoiceConfiguration).filter(
            VoiceConfiguration.ecosystem_id == 1
        ).first()
        
        assert deleted_config is None
    
    def test_voice_usage_analytics_tracking(self, db):
        """Test voice usage analytics tracking."""
        # Create voice usage analytics record
        analytics = VoiceUsageAnalytics(
            ecosystem_id=1,
            conversation_id=123,
            message_id=456,
            tool_call_id="speak_text_789",
            voice_type="tts",
            provider="elevenlabs",
            model_id="eleven_multilingual_v2",
            voice_id="Rachel",
            duration_ms=1200,
            audio_size_bytes=32000,
            success=True
        )
        
        db.add(analytics)
        db.commit()
        
        # Verify analytics record
        retrieved_analytics = db.query(VoiceUsageAnalytics).filter(
            VoiceUsageAnalytics.ecosystem_id == 1
        ).first()
        
        assert retrieved_analytics.voice_type == "tts"
        assert retrieved_analytics.success is True
        assert retrieved_analytics.duration_ms == 1200
```

### 3. End-to-End Testing

#### Complete Voice Chat Flow
**File**: `tests/e2e/test_voice_chat_flow.py`

```python
import pytest
from playwright.async_api import async_playwright

class TestVoiceChatFlow:
    @pytest.mark.asyncio
    async def test_complete_voice_chat_flow(self):
        """Test complete voice chat flow from frontend to backend."""
        async with async_playwright() as p:
            browser = await p.chromium.launch()
            page = await browser.new_page()
            
            # Navigate to chat page
            await page.goto("http://localhost:3000/chat")
            
            # Wait for chat interface to load
            await page.wait_for_selector('[data-testid="chat-input"]')
            
            # Test TTS tool execution
            await page.fill('[data-testid="chat-input"]', "Please say hello")
            await page.click('[data-testid="send-button"]')
            
            # Wait for TTS tool execution
            await page.wait_for_selector('[data-testid="tool-call-card"]')
            
            # Verify TTS tool card is displayed
            tts_card = await page.query_selector('[data-testid="tool-call-card"]')
            assert tts_card is not None
            
            # Verify audio player is present
            audio_player = await page.query_selector('audio')
            assert audio_player is not None
            
            # Test STT tool execution
            # Upload audio file
            await page.set_input_files('[data-testid="audio-upload"]', 'tests/fixtures/test_audio.mp3')
            
            # Wait for STT tool execution
            await page.wait_for_selector('[data-testid="transcription-result"]')
            
            # Verify transcription is displayed
            transcription = await page.text_content('[data-testid="transcription-result"]')
            assert transcription is not None
            assert len(transcription) > 0
            
            await browser.close()
    
    @pytest.mark.asyncio
    async def test_voice_settings_configuration(self):
        """Test voice settings configuration in frontend."""
        async with async_playwright() as p:
            browser = await p.chromium.launch()
            page = await browser.new_page()
            
            # Navigate to settings page
            await page.goto("http://localhost:3000/settings")
            
            # Navigate to voice settings tab
            await page.click('[data-testid="voice-settings-tab"]')
            
            # Test voice selection
            await page.select_option('[data-testid="voice-select"]', 'Drew')
            
            # Test auto-TTS toggle
            await page.check('[data-testid="auto-tts-toggle"]')
            
            # Save settings
            await page.click('[data-testid="save-voice-settings"]')
            
            # Verify settings were saved
            success_message = await page.text_content('[data-testid="success-message"]')
            assert "Voice settings saved" in success_message
            
            await browser.close()
```

### 4. Performance Testing

#### Voice Tool Performance Testing
**File**: `tests/performance/test_voice_performance.py`

```python
import pytest
import asyncio
import time
from modules.tools.voice.speak_text import SpeakTextTool

class TestVoicePerformance:
    @pytest.mark.asyncio
    async def test_tts_latency_requirements(self):
        """Test TTS latency meets requirements (< 3 seconds)."""
        tool = SpeakTextTool(ecosystem_id=1)
        
        start_time = time.time()
        result = await tool._execute({
            "text": "This is a performance test of the TTS system.",
            "voice_id": "Rachel"
        })
        end_time = time.time()
        
        latency = end_time - start_time
        assert latency < 3.0, f"TTS latency {latency}s exceeds 3s requirement"
        assert result["status"] == "completed"
    
    @pytest.mark.asyncio
    async def test_stt_latency_requirements(self):
        """Test STT latency meets requirements (< 5 seconds)."""
        tool = TranscribeAudioTool(ecosystem_id=1)
        
        start_time = time.time()
        result = await tool._execute({
            "audio_url": "https://storage.example.com/test_audio.mp3",
            "model_id": "scribe_v1"
        })
        end_time = time.time()
        
        latency = end_time - start_time
        assert latency < 5.0, f"STT latency {latency}s exceeds 5s requirement"
        assert result["status"] == "completed"
    
    @pytest.mark.asyncio
    async def test_concurrent_voice_operations(self):
        """Test concurrent voice operations don't cause issues."""
        tool = SpeakTextTool(ecosystem_id=1)
        
        # Create multiple concurrent TTS requests
        tasks = []
        for i in range(10):
            task = tool._execute({
                "text": f"Concurrent test message {i}",
                "voice_id": "Rachel"
            })
            tasks.append(task)
        
        # Execute all tasks concurrently
        results = await asyncio.gather(*tasks, return_exceptions=True)
        
        # Verify all requests completed successfully
        successful_results = [r for r in results if isinstance(r, dict) and r.get("status") == "completed"]
        assert len(successful_results) >= 8, "Too many concurrent requests failed"
    
    @pytest.mark.asyncio
    async def test_voice_tool_memory_usage(self):
        """Test voice tools don't cause memory leaks."""
        import psutil
        import os
        
        process = psutil.Process(os.getpid())
        initial_memory = process.memory_info().rss
        
        tool = SpeakTextTool(ecosystem_id=1)
        
        # Execute multiple voice operations
        for i in range(100):
            await tool._execute({
                "text": f"Memory test message {i}",
                "voice_id": "Rachel"
            })
        
        final_memory = process.memory_info().rss
        memory_increase = final_memory - initial_memory
        
        # Memory increase should be reasonable (< 100MB)
        assert memory_increase < 100 * 1024 * 1024, f"Memory increase {memory_increase} bytes is too high"
```

### 5. Security Testing

#### API Key Security Testing
**File**: `tests/security/test_voice_security.py`

```python
import pytest
from modules.tools.voice.base import BaseVoiceTool

class TestVoiceSecurity:
    @pytest.mark.asyncio
    async def test_api_key_isolation(self):
        """Test API keys are properly isolated between ecosystems."""
        # This test would verify that different ecosystems use different API keys
        # and that there's no cross-ecosystem data leakage
        
        tool_ecosystem_1 = SpeakTextTool(ecosystem_id=1)
        tool_ecosystem_2 = SpeakTextTool(ecosystem_id=2)
        
        # Verify different ecosystems get different API keys
        config_1 = await tool_ecosystem_1._get_voice_config()
        config_2 = await tool_ecosystem_2._get_voice_config()
        
        # This would need to be implemented based on actual API key management
        # assert config_1["api_key"] != config_2["api_key"]
    
    @pytest.mark.asyncio
    async def test_voice_data_isolation(self):
        """Test voice data is properly isolated between ecosystems."""
        # This test would verify that voice data from one ecosystem
        # is not accessible from another ecosystem
        
        # Implementation would depend on actual data isolation mechanisms
        pass
    
    @pytest.mark.asyncio
    async def test_voice_tool_permission_checking(self):
        """Test voice tools properly check user permissions."""
        # This test would verify that voice tools respect permission levels
        # and that unauthorized users cannot execute voice operations
        
        # Implementation would depend on actual permission checking mechanisms
        pass
```

### 6. Accessibility Testing

#### Voice Feature Accessibility
**File**: `tests/accessibility/test_voice_accessibility.py`

```python
import pytest
from playwright.async_api import async_playwright

class TestVoiceAccessibility:
    @pytest.mark.asyncio
    async def test_voice_controls_keyboard_navigation(self):
        """Test voice controls are accessible via keyboard navigation."""
        async with async_playwright() as p:
            browser = await p.chromium.launch()
            page = await browser.new_page()
            
            # Navigate to chat page
            await page.goto("http://localhost:3000/chat")
            
            # Test keyboard navigation to voice controls
            await page.keyboard.press('Tab')  # Navigate to audio upload button
            await page.keyboard.press('Enter')  # Activate audio upload
            
            # Verify audio upload dialog is accessible
            audio_upload = await page.query_selector('[data-testid="audio-upload"]')
            assert audio_upload is not None
            
            await browser.close()
    
    @pytest.mark.asyncio
    async def test_voice_controls_screen_reader_support(self):
        """Test voice controls have proper screen reader support."""
        async with async_playwright() as p:
            browser = await p.chromium.launch()
            page = await browser.new_page()
            
            # Navigate to chat page
            await page.goto("http://localhost:3000/chat")
            
            # Check for proper ARIA labels
            audio_upload = await page.query_selector('[data-testid="audio-upload"]')
            aria_label = await audio_upload.get_attribute('aria-label')
            assert aria_label is not None
            assert "audio" in aria_label.lower()
            
            await browser.close()
```

## Test Data Management

### 1. Test Audio Files
**Directory**: `tests/fixtures/audio/`

```
tests/fixtures/audio/
├── test_short.mp3          # Short audio file for quick tests
├── test_medium.mp3         # Medium audio file for standard tests
├── test_long.mp3           # Long audio file for performance tests
├── test_multilingual.mp3   # Multilingual audio for language tests
└── test_noisy.mp3          # Noisy audio for robustness tests
```

### 2. Test Configuration Files
**Directory**: `tests/fixtures/config/`

```
tests/fixtures/config/
├── voice_provider_test.yaml    # Test voice provider configuration
├── ecosystem_voice_test.json   # Test ecosystem voice settings
└── agent_voice_test.json       # Test agent voice configuration
```

### 3. Mock Data
**File**: `tests/fixtures/mocks/voice_mocks.py`

```python
# Mock ElevenLabs API responses
MOCK_TTS_RESPONSE = {
    "status": "completed",
    "output": {
        "audio_url": "https://storage.example.com/mock_audio.mp3",
        "format": "mp3",
        "provider": "elevenlabs",
        "model_id": "eleven_multilingual_v2",
        "voice_id": "Rachel",
        "latency_ms": 1200,
        "text_length": 50,
        "audio_size_bytes": 32000
    }
}

MOCK_STT_RESPONSE = {
    "status": "completed",
    "output": {
        "text": "This is a mock transcription",
        "segments": [
            {
                "text": "This is a mock transcription",
                "start": 0.0,
                "end": 2.5,
                "speaker": None
            }
        ],
        "language": "en",
        "provider": "elevenlabs",
        "model_id": "scribe_v1",
        "latency_ms": 1500,
        "audio_size_bytes": 25000
    }
}
```

## Test Environment Setup

### 1. Test Database
```bash
# Create test database
createdb laborforge_voice_test

# Run migrations
alembic upgrade head --sqlalchemy.url=postgresql://user:pass@localhost/laborforge_voice_test
```

### 2. Test Environment Variables
```bash
# Test environment configuration
export TEST_DATABASE_URL=postgresql://user:pass@localhost/laborforge_voice_test
export ELEVENLABS_API_KEY=test_api_key
export ELEVENLABS_TEST_MODE=true
export VOICE_CACHE_ENABLED=false
```

### 3. Test Docker Compose
**File**: `docker-compose.test.yml`

```yaml
version: '3.8'
services:
  api-test:
    build: .
    environment:
      - DATABASE_URL=postgresql://user:pass@db-test:5432/laborforge_voice_test
      - ELEVENLABS_API_KEY=test_api_key
      - ELEVENLABS_TEST_MODE=true
    depends_on:
      - db-test
  
  db-test:
    image: postgres:15
    environment:
      - POSTGRES_DB=laborforge_voice_test
      - POSTGRES_USER=user
      - POSTGRES_PASSWORD=pass
    ports:
      - "5433:5432"
```

## Test Execution

### 1. Unit Tests
```bash
# Run unit tests
pytest tests/tools/test_voice_tools.py -v

# Run with coverage
pytest tests/tools/test_voice_tools.py --cov=modules.tools.voice --cov-report=html
```

### 2. Integration Tests
```bash
# Run integration tests
pytest tests/integration/test_voice_integration.py -v

# Run with database
pytest tests/integration/test_voice_integration.py --db-url=postgresql://user:pass@localhost/laborforge_voice_test
```

### 3. End-to-End Tests
```bash
# Run E2E tests
pytest tests/e2e/test_voice_chat_flow.py -v

# Run with browser
pytest tests/e2e/test_voice_chat_flow.py --browser=chromium
```

### 4. Performance Tests
```bash
# Run performance tests
pytest tests/performance/test_voice_performance.py -v

# Run with performance monitoring
pytest tests/performance/test_voice_performance.py --monitor-performance
```

### 5. Security Tests
```bash
# Run security tests
pytest tests/security/test_voice_security.py -v

# Run with security scanning
pytest tests/security/test_voice_security.py --security-scan
```

## Test Reporting

### 1. Test Results
```bash
# Generate test report
pytest --html=reports/voice_test_report.html --self-contained-html

# Generate coverage report
pytest --cov=modules.tools.voice --cov-report=html --cov-report=term
```

### 2. Performance Metrics
```bash
# Generate performance report
pytest tests/performance/ --benchmark-json=reports/voice_performance.json
```

### 3. Security Report
```bash
# Generate security report
pytest tests/security/ --security-report=reports/voice_security_report.json
```

## Continuous Integration

### 1. GitHub Actions
**File**: `.github/workflows/voice-tests.yml`

```yaml
name: Voice Integration Tests

on:
  push:
    branches: [main, develop]
  pull_request:
    branches: [main]

jobs:
  voice-tests:
    runs-on: ubuntu-latest
    
    steps:
    - uses: actions/checkout@v3
    
    - name: Set up Python
      uses: actions/setup-python@v4
      with:
        python-version: '3.11'
    
    - name: Install dependencies
      run: |
        pip install -r requirements.txt
        pip install -r requirements-test.txt
    
    - name: Set up test database
      run: |
        createdb laborforge_voice_test
        alembic upgrade head --sqlalchemy.url=postgresql://user:pass@localhost/laborforge_voice_test
    
    - name: Run unit tests
      run: pytest tests/tools/test_voice_tools.py -v
    
    - name: Run integration tests
      run: pytest tests/integration/test_voice_integration.py -v
    
    - name: Run E2E tests
      run: pytest tests/e2e/test_voice_chat_flow.py -v
    
    - name: Upload test results
      uses: actions/upload-artifact@v3
      if: always()
      with:
        name: voice-test-results
        path: reports/
```

### 2. Test Monitoring
```bash
# Monitor test execution
pytest --monitor-tests --test-monitor-url=https://monitoring.example.com

# Send test results to monitoring
pytest --send-results --monitoring-token=your_token
```

This comprehensive testing strategy ensures the ElevenLabs voice integration is thoroughly tested across all dimensions while maintaining compatibility with existing LaborForge systems.
