# LangSmith Quick Start

## 🚀 5-Minute Setup

### Option 1: Run Setup Script (Easiest)

```powershell
.\scripts\setup-langsmith.ps1
```

This will:
1. Ask for your API key
2. Set up project name
3. Create `docker/.env` file
4. Show next steps

### Option 2: Manual Setup

**1. Create `docker/.env` file:**

```bash
# LangSmith Configuration
LANGSMITH_TRACING=true
LANGSMITH_API_KEY=your_key_here
LANGSMITH_ENDPOINT=https://api.smith.langchain.com
LANGSMITH_PROJECT=laborforge-dev

# Voice Sidecar
VOICE_SIDECAR_JWT_SECRET=dev-secret-change-in-production
```

**2. Get your API key:**
- Go to: https://smith.langchain.com/settings
- Click "Create API Key"
- Copy the key (starts with `lsv2_pt_...`)

**3. Paste your key in `docker/.env`:**
Replace `your_key_here` with your actual API key

**4. Restart API container:**
```powershell
docker-compose -f docker/docker-compose.dev.yml restart api
```

**5. Test it:**
- Send a message in chat
- Go to https://smith.langchain.com/
- Click on `laborforge-dev` project
- See your traces!

---

## 📊 What You'll See

Each trace shows:
- ✅ Every LLM call (prompt + response)
- ✅ Token counts and costs
- ✅ Latency per step
- ✅ Tool calls and results
- ✅ State changes
- ✅ Error stack traces with context

---

## 🐛 For Current Chat Issue

LangSmith will immediately show:
1. Is the LLM being called? (Yes/No)
2. What prompt is being sent?
3. What response is coming back?
4. Is the response being processed correctly?
5. Where is the output getting lost?

---

## 💰 Cost

- **Free tier**: 5,000 traces/month
- Perfect for development and debugging
- No credit card required

---

## 📚 Full Docs

See `docs/development/LANGSMITH_SETUP.md` for detailed guide.

---

## ✅ Checklist

- [ ] Get API key from https://smith.langchain.com/settings
- [ ] Create `docker/.env` file (or run setup script)
- [ ] Add your API key to `docker/.env`
- [ ] Restart API: `docker-compose -f docker/docker-compose.dev.yml restart api`
- [ ] Send a test message
- [ ] Check https://smith.langchain.com/ for traces
- [ ] Debug the chat issue with full visibility!

---

**Ready?** Run the setup script: `.\scripts\setup-langsmith.ps1` 🚀
