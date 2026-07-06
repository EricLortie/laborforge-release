# OpenRouter Provider Integration

## Overview

The OpenRouter provider is now fully integrated and functional, matching the capabilities of other providers (OpenAI, Gemini, HuggingFace) in the settings page.

## Dynamic Base URL Detection

The OpenRouter provider automatically detects the correct base URL for HTTP-Referer and X-Title headers through the following priority system:

### Priority Order

1. **Custom Config** (Highest Priority)
   ```yaml
   providers:
     openrouter:
       config_data:
         base_url: "https://myapp.example.com"
   ```

2. **Environment Variables**
   ```bash
   export FRONTEND_URL="https://myapp.example.com"
   export APP_URL="https://myapp.example.com"
   export BASE_URL="https://myapp.example.com"
   ```

3. **Vite Environment Variables**
   ```bash
   export VITE_APP_URL="https://myapp.example.com"
   ```

4. **Local Development Default** (Lowest Priority)
   - Automatically defaults to `http://laborforge.local:8080` for local development

## Docker Configuration

All Docker Compose files now include the `FRONTEND_URL` environment variable:

```yaml
# API Service
api:
  environment:
    - FRONTEND_URL=http://laborforge.local:8080
```

### Files Updated

- `docker/docker-compose.dev.yml`
- `docker/docker-compose.optimized.yml`
- `docker/docker-compose.safe-optimized.yml`
- `docker/docker-compose.yml`

## How It Works

1. **Provider Initialization**: When the OpenRouter provider is created, it calls `_get_base_url()`
2. **Environment Check**: The method checks environment variables in priority order
3. **Fallback**: If no environment variables are set, it uses the local development default
4. **Header Generation**: The detected URL is used for HTTP-Referer and X-Title headers

## Benefits

- ✅ **No Hardcoded URLs**: Automatically adapts to different environments
- ✅ **Local Development**: Works out of the box with `http://laborforge.local:8080`
- ✅ **Production Ready**: Can be configured via environment variables
- ✅ **OpenRouter Attribution**: Proper headers for OpenRouter's ranking system
- ✅ **Consistent**: Same pattern across all environments

## Usage Examples

### Local Development
```bash
# No configuration needed - automatically uses http://laborforge.local:8080
docker-compose -f docker/docker-compose.dev.yml up
```

### Production
```bash
# Set environment variable for production
export FRONTEND_URL="https://myapp.example.com"
docker-compose -f docker/docker-compose.optimized.yml up
```

### Custom Configuration
```yaml
# Override via provider config
providers:
  openrouter:
    config_data:
      base_url: "https://custom.example.com"
      http_referer: "https://custom.example.com"
      x_title: "CustomApp"
```

## Provider Capabilities

The OpenRouter provider now supports:

- ✅ **Dynamic Model Discovery** - Real-time model listing from OpenRouter API
- ✅ **Capability Detection** - Automatic detection of model capabilities
- ✅ **Connection Testing** - Safe connection testing for settings page
- ✅ **LangGraph Integration** - Full LangChain compatibility
- ✅ **Proper Attribution** - Correct headers for OpenRouter rankings

## Troubleshooting

### URL Detection Issues
If the provider is using the wrong URL:

1. **Check Environment Variables**:
   ```bash
   echo $FRONTEND_URL
   echo $APP_URL
   echo $BASE_URL
   ```

2. **Verify Docker Compose**:
   ```yaml
   environment:
     - FRONTEND_URL=http://laborforge.local:8080
   ```

3. **Check Provider Config**:
   ```yaml
   providers:
     openrouter:
       config_data:
         base_url: "your-url-here"
   ```

### OpenRouter API Issues
- Ensure `OPENROUTER_API_KEY` is set
- Verify the API key has proper permissions
- Check OpenRouter service status

## Related Files

- `modules/providers/openrouter.py` - Main provider implementation
- `docker/docker-compose*.yml` - Docker configuration files
- `docs/development/OPENROUTER_INTEGRATION.md` - This documentation 