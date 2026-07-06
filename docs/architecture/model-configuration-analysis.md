# Current Default Model Configuration Analysis

## Location
File: `imports/ecosystems/admin/ecosystem.yaml`

## Current Model Configuration

### ❌ Paid Models (Need to Replace)

1. **Text Generation**
   - Current: `openai:gpt-5-mini`
   - Status: ❌ **PAID** (OpenAI charges per token)
   - Used for: General chat, agent conversations

2. **Reasoning**
   - Current: `gemini:gemini-2.5-pro`
   - Status: ❌ **PAID** (Google Gemini Pro pricing)
   - Used for: Complex reasoning, multimodal tasks

3. **Image Generation**
   - Current: `openai:GPT-Image-1`
   - Status: ❌ **PAID** (OpenAI image generation pricing)
   - Used for: Image creation

4. **Image Analysis**
   - Current: `openai:gpt-5-mini`
   - Status: ❌ **PAID** (OpenAI charges per token)
   - Used for: Vision/multimodal analysis

5. **Audio Generation**
   - Current: `openrouter:openrouter/audio-large-v1`
   - Status: ⚠️ **UNKNOWN** (Generic OpenRouter model name - likely paid)
   - Used for: Text-to-speech

6. **Audio Transcription**
   - Current: `openai:whisper-1`
   - Status: ❌ **PAID** (OpenAI Whisper pricing)
   - Used for: Speech-to-text

7. **Video Generation**
   - Current: `openrouter:openrouter/video-gen-v1`
   - Status: ⚠️ **UNKNOWN** (Generic OpenRouter model name - likely paid)
   - Used for: Video creation

8. **Video Analysis**
   - Current: `openai:gpt-5-mini`
   - Status: ❌ **PAID** (OpenAI charges per token)
   - Used for: Video understanding

### ✅ Free Models (Already Good)

1. **Embedding**
   - Current: `ollama:bge-m3:latest`
   - Status: ✅ **FREE** (Local Ollama)
   - Used for: Document embeddings, RAG, semantic search
   - Quality: High-quality multilingual embeddings

---

## Recommended FREE Alternatives (October 2025)

### Primary Text & Reasoning Models

#### Option 1: OpenAI GPT-OSS 120B via OpenRouter (SELECTED)
- **Model**: `openrouter/openai/gpt-oss-120b`
- **Provider**: OpenRouter (free tier)
- **Capabilities**: Text generation, reasoning, function calling, tool use, chain-of-thought
- **Context**: 128k tokens
- **Parameters**: 120 billion
- **Quality**: Near-parity with OpenAI's proprietary models (GPT-4 level)
- **Released**: August 2025 by OpenAI
- **License**: Apache 2.0
- **Cost**: FREE via OpenRouter
- **Performance**: State-of-the-art reasoning, efficient on 80GB GPU

#### Option 2: Meta Llama via OpenRouter
- **Model**: `openrouter/meta-llama/llama-3.1-405b-instruct` (free tier)
- **Provider**: OpenRouter
- **Capabilities**: Text generation, function calling, reasoning
- **Context**: 128k tokens
- **Quality**: State-of-the-art open model
- **Cost**: FREE via OpenRouter

#### Option 3: Qwen via OpenRouter
- **Model**: `openrouter/qwen/qwen-2.5-72b-instruct`
- **Provider**: OpenRouter
- **Capabilities**: Text generation, multilingual, function calling
- **Context**: 32k tokens
- **Quality**: Excellent for diverse tasks
- **Cost**: FREE via OpenRouter

#### Option 4: Local Llama (Fallback)
- **Model**: `ollama:llama3.2`
- **Provider**: Ollama (local)
- **Capabilities**: Text generation, basic reasoning
- **Context**: 128k tokens
- **Quality**: Good for offline/local dev
- **Cost**: FREE (runs locally)

### Multimodal Models (Vision + Text)

#### Option 1: Llama 3.2 Vision (OpenRouter Free)
- **Model**: `openrouter/meta-llama/llama-3.2-90b-vision-instruct`
- **Provider**: OpenRouter (free tier)
- **Capabilities**: Vision, text generation, function calling
- **Context**: 128k tokens
- **Quality**: Excellent multimodal understanding
- **Cost**: FREE via OpenRouter
- **Use for**: Image analysis, video analysis

#### Option 2: Qwen VL (OpenRouter Free)
- **Model**: `openrouter/qwen/qwen-2-vl-72b-instruct`
- **Provider**: OpenRouter (free tier)
- **Capabilities**: Vision, text, multilingual
- **Context**: 32k tokens
- **Quality**: Strong vision capabilities
- **Cost**: FREE via OpenRouter

### Embeddings (Already Optimal)

- **Model**: `ollama:bge-m3:latest`
- **Provider**: Ollama (local)
- **Status**: ✅ KEEP AS-IS
- **Quality**: Industry-leading multilingual embeddings
- **Cost**: FREE

### Audio/Video/Image Generation

**Challenge**: True generative models for audio/video/images are **not available for free** via any provider as of October 2025.

**Recommendation**:
- Remove or mark as unavailable unless user configures paid providers
- For testing: Use placeholder/mock responses
- For production: Require explicit provider configuration with API keys

---

## Recommended Configuration (FREE TIER)

```yaml
model_config:
  text_generation:
    provider: "openrouter"
    model: "openai/gpt-oss-120b"  # FREE tier on OpenRouter, OpenAI's 120B open model
  
  embedding:
    provider: "ollama"
    model: "bge-m3:latest"  # Local, FREE, high quality
  
  reasoning:
    provider: "openrouter"
    model: "meta-llama/llama-3.1-405b-instruct"  # FREE tier, best reasoning
  
  image_analysis:
    provider: "openrouter"
    model: "meta-llama/llama-3.2-90b-vision-instruct"  # FREE tier, vision capable
  
  video_analysis:
    provider: "openrouter"
    model: "meta-llama/llama-3.2-90b-vision-instruct"  # FREE tier, same as image
  
  # Generative models - NO FREE ALTERNATIVES
  image_generation:
    provider: "disabled"
    model: "none"  # No free alternative available
  
  audio_generation:
    provider: "disabled"
    model: "none"  # No free alternative available
  
  audio_transcription:
    provider: "disabled"
    model: "none"  # No free alternative available
  
  video_generation:
    provider: "disabled"
    model: "none"  # No free alternative available
```

---

## Implementation Steps

### 1. Update `imports/ecosystems/admin/ecosystem.yaml`

Replace the `model_config` section with the free tier configuration above.

### 2. Verify OpenRouter Configuration

Ensure `imports/system/provider_configs.yaml` has OpenRouter configured:
- `http_referer`: Set to your domain
- `x_title`: Set to "LaborForge"
- `api_key_env`: `OPENROUTER_API_KEY`
- Free tier models properly supported

### 3. Update Agent Default Models

Check `imports/ecosystems/admin/agents/*.yaml` and update any agent-specific model overrides to use free models.

### 4. Test Free Tier Limits

OpenRouter free tier has rate limits:
- Monitor usage via OpenRouter dashboard
- Implement fallback to local Ollama if needed
- Consider caching for repeated queries

---

## Quality Comparison

| Capability | Current (Paid) | Recommended (Free) | Quality Impact |
|------------|----------------|-------------------|----------------|
| Text Gen | GPT-5-mini (paid) | GPT-OSS 120B (free) | ✅ Near GPT-4 quality |
| Reasoning | Gemini 2.5 Pro (paid) | Llama 3.1 405B (free) | ✅ Comparable |
| Vision | GPT-5-mini (paid) | Llama 3.2 90B Vision (free) | ✅ Comparable |
| Embeddings | BGE-M3 (free) | BGE-M3 (free) | ✅ No change |
| Image Gen | GPT-Image (paid) | **N/A** | ❌ Feature unavailable |
| Audio TTS | Whisper (paid) | **N/A** | ❌ Feature unavailable |
| Video Gen | Generic (paid) | **N/A** | ❌ Feature unavailable |

---

## Cost Savings

### Before (Current Configuration)
- Text Generation: $X per 1M tokens
- Reasoning: $Y per 1M tokens
- Vision: $Z per 1M tokens
- **Estimated Monthly Cost**: $50-500+ depending on usage

### After (Free Tier Configuration)
- Text Generation: **$0** (OpenRouter free tier)
- Reasoning: **$0** (OpenRouter free tier)
- Vision: **$0** (OpenRouter free tier)
- Embeddings: **$0** (Local Ollama)
- **Estimated Monthly Cost**: **$0**

**Savings: 100%**

---

## Notes on OpenRouter Free Tier

OpenRouter offers free access to several models through their free tier:
- **Rate Limits**: Generous but capped (check OpenRouter docs for current limits)
- **Model Availability**: May change over time
- **Quality**: Production-ready models from Meta, Alibaba, DeepSeek
- **Requirements**: 
  - Valid `OPENROUTER_API_KEY` (can get free key from OpenRouter)
  - Proper `http_referer` and `x_title` headers

**Alternative**: If OpenRouter free tier is exhausted, fall back to local Ollama models.

---

## Fallback Strategy

```yaml
# Primary: OpenRouter Free Tier
text_generation: "openrouter:deepseek/deepseek-chat"

# Fallback 1: OpenRouter Alternative Free Model
# text_generation: "openrouter:meta-llama/llama-3.1-405b-instruct"

# Fallback 2: Local Ollama
# text_generation: "ollama:llama3.2"
```

Implement cascading fallback logic in the code to try OpenRouter first, then fall back to Ollama if rate limited.

---

**End of Analysis**
