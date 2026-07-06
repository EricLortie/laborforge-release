# LangSmith Setup Guide

## Quick Setup (5 minutes)

### Step 1: Create docker/.env File

Create a file at `docker/.env` with the following content:

```bash
# LaborForge Environment Variables

# ============================================================================
# LangSmith Configuration (Observability & Tracing)
# ============================================================================
# Enable LangSmith tracing
LANGSMITH_TRACING=true

# Your LangSmith API key (paste your actual key here)
LANGSMITH_API_KEY=your_key_here

# LangSmith endpoint (use default unless in EU region)
LANGSMITH_ENDPOINT=https://api.smith.langchain.com

# Project name for organizing traces
LANGSMITH_PROJECT=laborforge-dev

# ============================================================================
# Voice Sidecar
# ============================================================================
VOICE_SIDECAR_JWT_SECRET=dev-secret-change-in-production
```

### Step 2: Get Your API Key

1. Go to https://smith.langchain.com/settings
2. Under "API Keys", click "Create API Key"
3. Give it a name like "LaborForge Dev"
4. Copy the key (starts with `lsv2_pt_...`)

### Step 3: Add Your API Key

Replace `your_key_here` in `docker/.env` with your actual API key:

```bash
LANGSMITH_API_KEY=lsv2_pt_abc123...
```

### Step 4: Restart API Container

```bash
docker-compose -f docker/docker-compose.dev.yml restart api
```

### Step 5: Verify Setup

Check the logs for LangSmith initialization:

```bash
docker logs laborforge-dev-api-1 --tail=20 | Select-String -Pattern "langsmith"
```

You should see environment variables being set.

### Step 6: Send a Test Message

1. Go to http://localhost:3000/chat
2. Send a message to an agent
3. Go to https://smith.langchain.com/
4. Click on your project (`laborforge-dev`)
5. You should see traces appearing!

---

## What LangSmith Shows You

### In Each Trace You'll See:
- **Full LLM call chain**: Every prompt, response, and intermediate step
- **Token usage**: Exact tokens used per call
- **Latency**: How long each step took
- **Errors**: Full stack traces with context
- **Tool calls**: What tools were called and with what arguments
- **State changes**: How the conversation state evolved

### Example Trace Structure:
```
ConversationGraph
├── Agent Node
│   ├── LLM Call (prompt)
│   │   ├── Input: User message + context
│   │   ├── Output: Agent response
│   │   └── Metadata: tokens, latency, model
│   └── Tool Calls (if any)
│       ├── Tool: web_search
│       └── Result: search results
└── Checkpointer Save
```

---

## Troubleshooting

### No Traces Appearing?

**Check environment variables:**
```bash
docker exec laborforge-dev-api-1 printenv | Select-String -Pattern "LANGSMITH"
```

Should show:
```
LANGSMITH_TRACING=true
LANGSMITH_API_KEY=lsv2_pt_...
LANGSMITH_ENDPOINT=https://api.smith.langchain.com
LANGSMITH_PROJECT=laborforge-dev
```

**Check logs for errors:**
```bash
docker logs laborforge-dev-api-1 --tail=100 | Select-String -Pattern "langsmith|tracing" -CaseSensitive:$false
```

### API Key Invalid?

- Make sure you copied the full key (starts with `lsv2_pt_`)
- Check for extra spaces or newlines
- Generate a new key if needed

### Wrong Region?

If you signed up in EU:
```bash
LANGSMITH_ENDPOINT=https://eu.api.smith.langchain.com
```

---

## Advanced: Per-Ecosystem Projects

You can organize traces by ecosystem by setting the project name dynamically.

In `runtime/api.py` startup hook, add:

```python
# Set LangSmith project per ecosystem
os.environ["LANGSMITH_PROJECT"] = f"ecosystem-{ecosystem_id}"
```

This creates separate projects for each ecosystem in LangSmith.

---

## What's Next?

After LangSmith is working:

1. **Debug the current chat issue**: Look at the trace to see where output is getting lost
2. **Optimize prompts**: Use LangSmith's playground to test different prompts
3. **Track costs**: Monitor token usage across all conversations
4. **Evaluate agents**: Set up test datasets and evaluation runs

---

## Cost

- **Free tier**: 5,000 traces/month (plenty for development)
- **Team tier**: $39/month for 25,000 traces
- **Enterprise**: Custom pricing

For debugging and development, free tier is perfect!

---

## Links

- **LangSmith Dashboard**: https://smith.langchain.com/
- **API Keys**: https://smith.langchain.com/settings
- **Documentation**: https://docs.smith.langchain.com/
- **Trace Examples**: https://docs.smith.langchain.com/tracing

---

## Integration Status

✅ Environment variables configured  
✅ Automatic tracing enabled (LangChain integration)  
⏳ Waiting for your API key  
⏳ Restart container  
⏳ Verify traces appear
