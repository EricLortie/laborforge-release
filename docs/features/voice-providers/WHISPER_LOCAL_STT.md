# Whisper Local STT Provider

**Status**: ✅ Implemented (v0.9.50)  
**Type**: Local Speech-to-Text Provider  
**Dependencies**: `faster-whisper>=1.1.0`

---

## Overview

The Whisper provider enables **local, offline speech-to-text transcription** using OpenAI's Whisper models via the faster-whisper library. This provides a free, high-quality alternative to cloud-based STT services, perfect for local development, offline environments, and cost-sensitive deployments.

### Key Features

- ✅ **7 Whisper Models**: From tiny (39M params) to large-v3-turbo (809M params)
- ✅ **No API Keys Required**: Fully local inference
- ✅ **Offline Capable**: Works without internet after model download
- ✅ **99 Languages**: Multilingual support across all models
- ✅ **Automatic Downloads**: Models downloaded on first use via Hugging Face
- ✅ **Configurable Compute**: CPU/CUDA support with int8/float16/float32
- ✅ **UI Integration**: Full integration with agent voice model selectors
- ✅ **Resource Efficient**: int8 quantization reduces memory usage

---

## Quick Start

### 1. Enable Whisper Provider

Whisper is automatically enabled in the system via `imports/system/provider_configs.yaml`:

```yaml
whisper:
  client_class: "modules.providers.whisper:Client"
  display_name: "Whisper (Local)"
  provider_type: "local"
  is_enabled: true
```

### 2. Select a Model

**Recommended for Local Development**: `whisper-small`
- **Size**: 244M parameters
- **Memory**: ~2GB RAM
- **Speed**: 6x realtime
- **Quality**: Very Good

Choose your model based on resources:

| Use Case | Recommended Model | RAM | Speed |
|----------|-------------------|-----|-------|
| Quick Testing | whisper-tiny | 1GB | 32x realtime |
| Development | whisper-small | 2GB | 6x realtime |
| Production | whisper-medium | 5GB | 2x realtime |
| High Accuracy | whisper-large-v3-turbo | 6GB | 8x realtime |
| Best Quality | whisper-large-v3 | 10GB | 1x realtime |

### 3. Configure Agent

In the Agent Edit Form → Models Tab:

1. **Voice Model Selector**:
   - Provider: `whisper`
   - Model: `whisper-small` (or your choice)

2. **Automatic Integration**:
   - No additional configuration needed
   - Model will be downloaded on first transcription
   - Cache location: `~/.cache/huggingface/hub/`

### 4. Set Ecosystem Defaults (Optional)

In Settings → Model Configuration:

1. Navigate to **Audio Transcription** card
2. Select: `whisper:whisper-small`
3. Save

All agents in the ecosystem will inherit this default unless overridden.

---

## Model Comparison

### Performance vs Quality

```
Quality ↑
  │
  │  ┌─────────── large-v3 (10GB)
  │  │
  │  ├─────────── large-v3-turbo (6GB) ⭐ Best balance
  │  │
  │  ├─────────── medium (5GB)
  │  │
  │  ├────────── small (2GB) ⭐ Recommended dev
  │  │
  │  ├────────── base (1GB)
  │  │
  │  └────────── tiny (1GB)
  │
  └────────────────────────────────────────────→ Speed
     Slower                              Faster
```

### Detailed Specifications

#### whisper-tiny
- **Parameters**: 39M
- **Memory**: ~1GB RAM/VRAM
- **Speed**: 32x realtime
- **Quality**: Fair
- **Best for**: Quick transcription, CI/CD testing
- **Languages**: 99 (multilingual)

#### whisper-base
- **Parameters**: 74M
- **Memory**: ~1GB RAM/VRAM
- **Speed**: 16x realtime
- **Quality**: Good
- **Best for**: Lightweight development
- **Languages**: 99 (multilingual)

#### whisper-small ⭐ RECOMMENDED
- **Parameters**: 244M
- **Memory**: ~2GB RAM/VRAM
- **Speed**: 6x realtime
- **Quality**: Very Good
- **Best for**: Local development, standard transcription
- **Languages**: 99 (multilingual)
- **Notes**: Best balance for Docker environments

#### whisper-medium
- **Parameters**: 769M
- **Memory**: ~5GB RAM/VRAM
- **Speed**: 2x realtime
- **Quality**: Excellent
- **Best for**: Production deployments
- **Languages**: 99 (multilingual)

#### whisper-large-v2
- **Parameters**: 1550M
- **Memory**: ~10GB RAM/VRAM
- **Speed**: 1x realtime
- **Quality**: Best
- **Best for**: Critical accuracy needs
- **Languages**: 99 (multilingual)

#### whisper-large-v3
- **Parameters**: 1550M
- **Memory**: ~10GB RAM/VRAM
- **Speed**: 1x realtime
- **Quality**: Best
- **Best for**: Latest accuracy improvements
- **Languages**: 99 (multilingual)
- **Notes**: State-of-the-art as of 2024

#### whisper-large-v3-turbo ⭐ PRODUCTION
- **Parameters**: 809M
- **Memory**: ~6GB RAM/VRAM
- **Speed**: 8x realtime
- **Quality**: Excellent
- **Best for**: High-quality production with speed requirements
- **Languages**: 99 (multilingual)
- **Notes**: Best production model for most use cases

---

## Configuration Options

### Provider-Level Config

Edit `imports/system/provider_configs.yaml`:

```yaml
whisper:
  config_data:
    device: "auto"       # Options: "cpu", "cuda", "auto"
    compute_type: "int8" # Options: "int8", "float16", "float32"
    download_root: null  # Optional: custom model cache location
    timeout: 300         # Timeout for model downloads (seconds)
```

### Device Settings

| Device | When to Use | Performance |
|--------|-------------|-------------|
| `auto` | **Default** - Auto-detects GPU | Best flexibility |
| `cuda` | Force GPU (requires NVIDIA GPU + CUDA) | Fastest |
| `cpu` | Force CPU (no GPU requirement) | Slower, universally compatible |

### Compute Type Settings

| Type | Memory Usage | Quality | Speed | Recommended For |
|------|--------------|---------|-------|-----------------|
| `int8` | **Lowest** | Excellent | Fast | **Default - Local Dev** |
| `float16` | Medium | Excellent | Medium | GPU inference |
| `float32` | Highest | Best | Slowest | Research, maximum accuracy |

**Recommendation**: Use `int8` for local development - it provides excellent quality with minimal memory usage.

---

## Architecture Integration

### Provider Class

**File**: `modules/providers/whisper.py`

```python
from modules.providers.whisper import Client

# Initialize Whisper client
whisper_client = Client(
    device="auto",
    compute_type="int8"
)

# List available models
models = whisper_client.list_models()

# Transcribe audio
result = whisper_client.transcribe(
    audio_file="path/to/audio.wav",
    model_name="whisper-small",
    language="en"  # Optional: auto-detected if omitted
)

print(result["text"])
print(result["language"])  # Detected language
print(result["segments"])  # Timestamped segments
```

### UI Integration

The Whisper provider automatically integrates with:

1. **Agent Models Tab** (`frontend/src/components/agents/tabs/ModelsTab.tsx`):
   - Voice Model selector shows all Whisper models
   - Metadata displays resource requirements

2. **Model Configuration Settings** (`frontend/src/components/settings/ModelConfigurationTab.tsx`):
   - Audio Transcription capability card
   - Ecosystem-level default model selection

3. **Cascading Configuration**:
   - System default → Ecosystem default → Agent override
   - Whisper models respect all configuration layers

### Dynamic Model Discovery

Models are discovered automatically via:

```python
# In modules/providers/whisper.py
def list_models(self) -> List[Dict[str, Any]]:
    """Returns list of 7 Whisper models with metadata"""
    return [
        {
            "name": "whisper-small",
            "display_name": "Whisper Small",
            "capabilities": ["speech_to_text", "audio_transcription", "multilingual"],
            "metadata": {
                "parameters": "244M",
                "ram_gb": 2,
                "speed": "6x realtime",
                "quality": "very_good",
                "recommended": True
            }
        },
        # ... other models
    ]
```

No manual seeding required - models appear in UI automatically after provider is enabled.

---

## Usage Examples

### Basic Transcription

```python
from modules.providers.whisper import Client

client = Client()

result = client.transcribe(
    audio_file="interview.wav",
    model_name="whisper-small"
)

print(f"Transcribed: {result['text']}")
print(f"Language: {result['language']} ({result['language_probability']:.2f})")
print(f"Duration: {result['duration']} seconds")
```

### With Language Specification

```python
# Force Spanish transcription
result = client.transcribe(
    audio_file="spanish_audio.mp3",
    model_name="whisper-small",
    language="es"
)
```

### Timestamped Segments

```python
result = client.transcribe(
    audio_file="meeting.wav",
    model_name="whisper-medium"
)

for segment in result["segments"]:
    print(f"[{segment['start']:.2f}s - {segment['end']:.2f}s]: {segment['text']}")
```

### Agent Integration

Agents automatically use the configured Whisper model when:
- Voice input is received
- STT transcription is needed
- Audio processing is triggered

Configuration hierarchy:
1. **Agent-level override** (if set)
2. **Ecosystem default** (if set)
3. **System default** (fallback)

---

## Resource Requirements

### Docker Environment

**Recommended Docker Settings for Local Dev**:

```yaml
# docker-compose.dev.yml
api:
  mem_limit: 4g  # Minimum for whisper-small
  cpus: "2.0"
```

**Memory Requirements by Model**:
- `whisper-tiny/base`: 2GB total container memory
- `whisper-small`: 4GB total container memory ⭐
- `whisper-medium`: 8GB total container memory
- `whisper-large-*`: 12GB+ total container memory

### Model Cache

Models are cached at:
- **Default**: `~/.cache/huggingface/hub/`
- **Docker**: `/root/.cache/huggingface/hub/` (inside container)
- **Custom**: Set via `download_root` in provider config

**Cache Size**:
- `whisper-tiny`: ~150MB
- `whisper-small`: ~500MB
- `whisper-medium`: ~1.5GB
- `whisper-large-v3`: ~3GB

**First Run**: Model download happens on first transcription, taking 30 seconds to 5 minutes depending on internet speed.

---

## Performance Benchmarks

### Speed (on modern CPU)

| Model | Realtime Factor | 1min Audio | 10min Audio |
|-------|----------------|------------|-------------|
| tiny | 32x | 2 seconds | 20 seconds |
| base | 16x | 4 seconds | 40 seconds |
| small | 6x | 10 seconds | 100 seconds |
| medium | 2x | 30 seconds | 5 minutes |
| large-v3-turbo | 8x | 8 seconds | 80 seconds |
| large-v3 | 1x | 60 seconds | 10 minutes |

*Benchmarks: Intel i7-10th gen, 16GB RAM, no GPU*

### GPU Acceleration

With NVIDIA GPU + CUDA:
- **4-10x faster** than CPU
- Enable with `device: "cuda"` in config
- Requires CUDA-compatible Docker image

---

## Troubleshooting

### Model Download Issues

**Problem**: Model fails to download on first use

**Solutions**:
1. Check internet connectivity
2. Verify Hugging Face Hub is accessible
3. Check disk space (models are 150MB-3GB)
4. Set custom `download_root` if default cache is read-only

```yaml
whisper:
  config_data:
    download_root: "/app/models/whisper"  # Custom location
```

### Memory Errors

**Problem**: Container OOM (Out of Memory)

**Solutions**:
1. Use smaller model (`whisper-tiny` or `whisper-base`)
2. Increase Docker memory limit
3. Use `int8` compute type (default)
4. Close other containers to free memory

### Slow Transcription

**Problem**: Transcription is too slow

**Solutions**:
1. **Use smaller model**: `whisper-small` is 6x faster than `whisper-medium`
2. **Enable GPU**: Set `device: "cuda"` (requires NVIDIA GPU)
3. **Use turbo model**: `whisper-large-v3-turbo` is 8x faster than `large-v3`
4. **Reduce audio length**: Process shorter segments

### CUDA Not Available

**Problem**: GPU not detected despite having NVIDIA GPU

**Solutions**:
1. Verify CUDA is installed on host
2. Check Docker has GPU access (`docker run --gpus all`)
3. Use `device: "auto"` to fallback to CPU gracefully
4. Install NVIDIA Container Toolkit

---

## Comparison with Cloud STT Providers

| Feature | Whisper (Local) | Deepgram | OpenAI Whisper API |
|---------|----------------|----------|-------------------|
| **Cost** | Free | $0.0043/min | $0.006/min |
| **Internet** | After download | Required | Required |
| **Privacy** | 100% local | Cloud | Cloud |
| **Speed** | 1-32x realtime | <2s latency | <2s latency |
| **Quality** | State-of-the-art | Excellent | State-of-the-art |
| **Languages** | 99 | 36 | 99 |
| **Setup** | Automatic | API key | API key |
| **Streaming** | No | Yes | No |
| **Best For** | Dev, offline | Production | Simple integration |

**Use Whisper when**:
- Developing locally
- Need offline capability
- Want zero transcription costs
- Processing sensitive audio (HIPAA, GDPR)
- Have adequate CPU/GPU resources

**Use Cloud STT when**:
- Need real-time streaming
- Want minimal server resources
- Require <2s latency
- Processing high volumes (cloud scales better)

---

## Best Practices

### Local Development

1. **Use `whisper-small`**: Best balance for Docker environments
2. **Enable `int8`**: Reduces memory by 4x with minimal quality loss
3. **Cache models**: Mount `/root/.cache/huggingface` volume to persist downloads
4. **Set memory limits**: Allocate 2x model RAM requirement for container

### Production Deployment

1. **Pre-download models**: Include in Docker image or init script
2. **Use `whisper-large-v3-turbo`**: Best quality-to-speed ratio
3. **Enable GPU if available**: 4-10x performance improvement
4. **Monitor memory**: Whisper models load entirely into RAM
5. **Consider cloud STT**: For high-volume, real-time needs

### Agent Configuration

1. **Set ecosystem defaults**: Reduces per-agent configuration
2. **Override for specialized agents**: High-accuracy agents use `large-v3`
3. **Document resource needs**: Inform users of memory requirements
4. **Test before production**: Verify model fits in container memory

---

## Future Enhancements

### Planned Features

- [ ] **Real-time streaming**: Add support for incremental transcription
- [ ] **Voice Activity Detection (VAD)**: Automatic silence removal
- [ ] **Speaker diarization**: Identify and separate multiple speakers
- [ ] **Custom fine-tuning**: Support for domain-specific models
- [ ] **Batch processing**: Parallel transcription of multiple files
- [ ] **Quality presets**: Easy toggle between speed/quality modes

### Community Contributions

Want to improve Whisper integration? Areas for contribution:
- GPU optimization and benchmarking
- Alternative backends (Whisper.cpp, onnxruntime)
- WebSocket streaming support
- Model compression and quantization
- Language-specific fine-tuning

---

## Related Documentation

- [Voice Provider Architecture](./VOICE_PROVIDER_ARCHITECTURE.md)
- [Audio Configuration Guide](../../tutorials/audio-configuration.md)
- [Docker Memory Management](../../architecture/DOCKER_MEMORY_MANAGEMENT.md)
- [Provider Implementation Guide](../../development/provider-implementation.md)

---

## Support

For issues related to:
- **Whisper models**: [OpenAI Whisper GitHub](https://github.com/openai/whisper)
- **faster-whisper**: [faster-whisper GitHub](https://github.com/guillaumekln/faster-whisper)
- **LaborForge integration**: Open an issue in the main repository

---

**Version**: 0.9.50  
**Last Updated**: 2025-10-12  
**Implemented By**: AI Agent (Cursor)


