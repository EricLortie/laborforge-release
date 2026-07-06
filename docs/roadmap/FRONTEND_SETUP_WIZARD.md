# Frontend Setup Wizard Design

## Overview

When the platform is in a non-OPERATIONAL state, the landing page transforms from a marketing page into an installation wizard. This wizard collects minimal information to bootstrap the platform and initiate a conversation with the Admin Agent.

## Core Principle

**The wizard is just a conversation starter.**

The form doesn't configure the platform—it gathers enough context to begin a meaningful conversation with the Admin Agent, who will do the actual configuration through MCP tools.

```
┌──────────────────────────────────────────────────────────────────┐
│                     Traditional Setup                             │
│  Form → Save to DB → Configured                                  │
└──────────────────────────────────────────────────────────────────┘

┌──────────────────────────────────────────────────────────────────┐
│                     LaborForge Setup                              │
│  Form → Context for Admin Agent → Agent Conversation → Configured│
│              ↓                            ↓                       │
│         "Here's who I am"         "Let me set that up for you"   │
└──────────────────────────────────────────────────────────────────┘
```

---

## What The Wizard Needs to Collect

### Essential (Required to Start)

1. **Platform Identity**
   - Platform name (what to call this instance)
   - Your name/role (who the Admin Agent is talking to)

2. **LLM Provider Key**
   - Without this, the Admin Agent can't think
   - One working key is all that's needed
3. **Default Text Model**
   - Required for the Admin Agent to start
   - Must match the selected provider

### Optional (Enriches the Conversation)

4. **What you're building** - Context for the Admin Agent
5. **How you'll use it** - Personal, team, enterprise
6. **Domain** - For future production deployment

---

## Three UI Approaches

### Approach 1: Linear Stepper (WordPress-style)

```
┌─────────────────────────────────────────────────────────────────┐
│                    Welcome to LaborForge                         │
│                                                                  │
│  ━━━━━━●━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━  │
│  Identity      LLM Key      Ready                                │
│                                                                  │
│  ┌─────────────────────────────────────────────────────────────┐│
│  │                                                             ││
│  │   What should we call your platform?                        ││
│  │   ┌─────────────────────────────────────────────────────┐   ││
│  │   │ My AI Platform                                      │   ││
│  │   └─────────────────────────────────────────────────────┘   ││
│  │                                                             ││
│  │   What's your name?                                         ││
│  │   ┌─────────────────────────────────────────────────────┐   ││
│  │   │                                                     │   ││
│  │   └─────────────────────────────────────────────────────┘   ││
│  │                                                             ││
│  │   Your email (for the admin account)                        ││
│  │   ┌─────────────────────────────────────────────────────┐   ││
│  │   │                                                     │   ││
│  │   └─────────────────────────────────────────────────────┘   ││
│  │                                                             ││
│  └─────────────────────────────────────────────────────────────┘│
│                                                                  │
│                                        [Back]  [Continue →]      │
└─────────────────────────────────────────────────────────────────┘
```

**Pros:**
- Familiar pattern (WordPress, Notion, etc.)
- Clear progress indication
- Easy to add validation per step
- Mobile-friendly

**Cons:**
- Feels like configuration, not conversation
- Multiple clicks to complete
- Doesn't hint at the agent-driven nature

### Approach 2: Single Page with Sections

```
┌─────────────────────────────────────────────────────────────────┐
│                                                                  │
│              🏗️ Let's Set Up Your Platform                      │
│                                                                  │
│  ┌─────────────────────────────────────────────────────────────┐│
│  │  WHO YOU ARE                                                ││
│  │  ─────────────────────────────────────────────────────────  ││
│  │  Your Name         ┌──────────────────────────────┐         ││
│  │                    │                              │         ││
│  │                    └──────────────────────────────┘         ││
│  │  Email             ┌──────────────────────────────┐         ││
│  │                    │                              │         ││
│  │                    └──────────────────────────────┘         ││
│  └─────────────────────────────────────────────────────────────┘│
│                                                                  │
│  ┌─────────────────────────────────────────────────────────────┐│
│  │  YOUR PLATFORM                                              ││
│  │  ─────────────────────────────────────────────────────────  ││
│  │  Platform Name     ┌──────────────────────────────┐         ││
│  │                    │ LaborForge                   │         ││
│  │                    └──────────────────────────────┘         ││
│  │  What's it for?    ┌──────────────────────────────┐         ││
│  │                    │ Building AI agents for...    │         ││
│  │                    └──────────────────────────────┘         ││
│  └─────────────────────────────────────────────────────────────┘│
│                                                                  │
│  ┌─────────────────────────────────────────────────────────────┐│
│  │  LLM PROVIDER (required)                              🔑    ││
│  │  ─────────────────────────────────────────────────────────  ││
│  │                                                             ││
│  │  ○ OpenAI     ○ Anthropic     ○ OpenRouter     ○ Other     ││
│  │                                                             ││
│  │  API Key           ┌──────────────────────────────┐         ││
│  │                    │ sk-...                       │         ││
│  │                    └──────────────────────────────┘         ││
│  │                                           [Test Key]        ││
│  └─────────────────────────────────────────────────────────────┘│
│                                                                  │
│                          [🚀 Start Platform]                     │
│                                                                  │
└─────────────────────────────────────────────────────────────────┘
```

**Pros:**
- Everything visible at once
- Quick to complete
- Easy to review before submitting
- Feels lightweight

**Cons:**
- Can feel overwhelming
- Scrolling on mobile
- All-or-nothing validation

### Approach 3: Conversational / Chat-First (Recommended)

```
┌─────────────────────────────────────────────────────────────────┐
│                                                                  │
│     ┌─────────────────────────────────────────────────────┐     │
│     │  ┌──────┐                                           │     │
│     │  │ 🤖  │  Hi! I'm the Admin Agent. I'll help you   │     │
│     │  │      │  set up your platform.                    │     │
│     │  └──────┘                                           │     │
│     │                                                     │     │
│     │  Before we can chat, I need one thing:              │     │
│     │                                                     │     │
│     │  ┌─────────────────────────────────────────────┐    │     │
│     │  │  🔑 LLM Provider                            │    │     │
│     │  │                                             │    │     │
│     │  │  ○ OpenAI    ○ Anthropic    ○ OpenRouter   │    │     │
│     │  │                                             │    │     │
│     │  │  API Key:                                   │    │     │
│     │  │  ┌───────────────────────────────────────┐  │    │     │
│     │  │  │                                       │  │    │     │
│     │  │  └───────────────────────────────────────┘  │    │     │
│     │  │                                             │    │     │
│     │  │           [Connect & Continue]              │    │     │
│     │  └─────────────────────────────────────────────┘    │     │
│     │                                                     │     │
│     │  Once connected, we'll figure out the rest         │     │
│     │  together through conversation.                     │     │
│     │                                                     │     │
│     │  ─────────────────────────────────────────────────  │     │
│     │                                                     │     │
│     │  Optional: Tell me about yourself                   │     │
│     │  ┌─────────────────────────────────────────────┐    │     │
│     │  │ Your name                                   │    │     │
│     │  └─────────────────────────────────────────────┘    │     │
│     │  ┌─────────────────────────────────────────────┐    │     │
│     │  │ What are you building?                      │    │     │
│     │  └─────────────────────────────────────────────┘    │     │
│     │                                                     │     │
│     └─────────────────────────────────────────────────────┘     │
│                                                                  │
└─────────────────────────────────────────────────────────────────┘
```

After the key is provided, it becomes a real chat:

```
┌─────────────────────────────────────────────────────────────────┐
│                                                                  │
│     ┌─────────────────────────────────────────────────────┐     │
│     │                                                     │     │
│     │  ┌──────┐                                           │     │
│     │  │ 🤖  │  Great! I'm connected and ready.          │     │
│     │  │      │                                           │     │
│     │  └──────┘  I see you're Sarah, building a          │     │
│     │           customer support platform.                │     │
│     │                                                     │     │
│     │           Let me set up your platform. I'll:        │     │
│     │           • Create your admin account               │     │
│     │           • Set up the core ecosystems              │     │
│     │           • Configure your LLM provider             │     │
│     │                                                     │     │
│     │           Should I also create some sample agents   │     │
│     │           to explore, or keep it minimal?           │     │
│     │                                                     │     │
│     │  ─────────────────────────────────────────────────  │     │
│     │  ┌─────────────────────────────────────────────┐    │     │
│     │  │ Include samples, I want to explore          │    │     │
│     │  └─────────────────────────────────────────────┘    │     │
│     │                      [Send]                         │     │
│     └─────────────────────────────────────────────────────┘     │
│                                                                  │
└─────────────────────────────────────────────────────────────────┘
```

**Pros:**
- Immediately demonstrates the platform's nature
- Minimal required fields (just the LLM key)
- Natural transition to full chat
- Context flows into first conversation
- Agent does heavy lifting

**Cons:**
- More complex to implement
- Requires Admin Agent to be functional first (chicken-egg)
- May feel unusual to some users

---

## Recommended Approach: Hybrid

Combine Approach 2 (single page) for initial collection with Approach 3 (conversational) for configuration:

### Phase 1: Minimal Gate

```
┌─────────────────────────────────────────────────────────────────┐
│                                                                  │
│            🏗️ Welcome to LaborForge                             │
│                                                                  │
│     To get started, I need to connect to an LLM.                │
│                                                                  │
│     ┌─────────────────────────────────────────────────────┐     │
│     │                                                     │     │
│     │   Provider:   ○ OpenAI  ● Anthropic  ○ OpenRouter  │     │
│     │                                                     │     │
│     │   API Key:    ┌───────────────────────────────────┐│     │
│     │               │ sk-ant-...                        ││     │
│     │               └───────────────────────────────────┘│     │
│     │                                                     │     │
│     │   ┌───────────────┐                                │     │
│     │   │  ● Valid key  │  (tested against API)         │     │
│     │   └───────────────┘                                │     │
│     │                                                     │     │
│     └─────────────────────────────────────────────────────┘     │
│                                                                  │
│     ─────────────────────────────────────────────────────────   │
│                                                                  │
│     Optional context for your first conversation:               │
│                                                                  │
│     Your name:           ┌──────────────────────────────┐       │
│                          │                              │       │
│                          └──────────────────────────────┘       │
│                                                                  │
│     Platform name:       ┌──────────────────────────────┐       │
│                          │ LaborForge                   │       │
│                          └──────────────────────────────┘       │
│                                                                  │
│     What are you building? (helps the agent help you)           │
│     ┌─────────────────────────────────────────────────────┐     │
│     │ I'm building a customer support platform for       │     │
│     │ my small business...                               │     │
│     └─────────────────────────────────────────────────────┘     │
│                                                                  │
│                    [🚀 Start Setup Conversation]                 │
│                                                                  │
│     This will seed the database and open a chat with the        │
│     Admin Agent to complete configuration.                       │
│                                                                  │
└─────────────────────────────────────────────────────────────────┘
```

### Phase 2: Setup Conversation (full chat UI)

After clicking "Start Setup Conversation":

1. **Backend actions:**
   - Save the LLM provider config to `config/api_keys.yaml` (or env)
   - Run minimal seed (admin ecosystem + admin agent)
   - Create user account with provided email

2. **Frontend transition:**
   - Redirect to chat interface with Admin Agent
   - Pre-populate first message with context:

```
System message to Admin Agent:
─────────────────────────────────────────────────────
This is a new platform setup. The user provided:
- Name: Sarah
- Platform name: CustomerBot
- Purpose: Building a customer support platform for small business
- LLM Provider: Anthropic (configured)

Help them complete setup by:
1. Confirming their admin account is created
2. Offering to create sample ecosystems/agents
3. Asking about their specific needs
4. Suggesting next steps

Use your setup MCP tools to configure the platform based on their responses.
─────────────────────────────────────────────────────

Admin Agent response:
"Hi Sarah! I've got your platform 'CustomerBot' initialized. Your admin account is ready.

Since you're building customer support, I can set up some helpful starting points:
- A 'Support' ecosystem for your agents
- A sample Support Agent with customer service persona
- Integration suggestions for your use case

Want me to create these, or would you prefer to start from scratch?"
```

---

## Implementation Path

### Iteration 1: Simple Form → Seed → Dashboard (Now)

Build the simplest version that works:

1. **Setup page** at `/setup` (or landing page when `needs_setup`)
   - Provider selector + API key
   - Platform name
   - Admin email
   - Submit → calls `/api/setup/bootstrap`

2. **Bootstrap endpoint** runs:
   - Saves config
   - Runs existing seed
   - Creates admin user
   - Returns success

3. **Redirect** to dashboard/chat

### Iteration 2: Add Conversation Flow (Next)

Enhance with conversational setup:

1. After basic bootstrap, redirect to Admin Agent chat
2. Admin Agent sees setup context in system message
3. Agent guides remaining configuration

### Iteration 3: Full MCP Integration (Future)

Admin Agent gets setup MCP tools:
- `create_ecosystem`
- `create_agent`
- `configure_provider`
- `install_integration`

Agent can fully configure platform through conversation.

---

## Technical Implementation

### Frontend Components

```
frontend/src/
├── pages/
│   └── setup/
│       ├── SetupPage.tsx           # Main setup page
│       ├── ProviderSelector.tsx    # LLM provider selection
│       ├── ApiKeyInput.tsx         # Key input with validation
│       └── SetupProgress.tsx       # Progress indicator
│
├── hooks/
│   └── useSetupStatus.ts           # Hook for /api/setup/status
│
└── components/
    └── setup/
        ├── SetupGate.tsx           # HOC that shows setup if needed
        └── SetupComplete.tsx       # Success state
```

### API Endpoints

```
/api/setup/
├── status              # GET - Current setup status
├── needs-setup         # GET - Quick boolean check
├── validate-key        # POST - Test an API key
└── bootstrap           # POST - Run initial setup
```

### App.tsx Integration

```tsx
function App() {
  const { data: setupStatus, isLoading } = useSetupStatus();

  if (isLoading) return <LoadingScreen />;

  // If setup needed, show setup page instead of marketing
  if (setupStatus?.needs_setup) {
    return <SetupPage initialState={setupStatus.state} />;
  }

  // Normal app
  return <RouterProvider router={router} />;
}
```

---

## Fields Summary

| Field | Required | Purpose |
|-------|----------|---------|
| LLM Provider | Yes | Admin Agent needs to think |
| API Key | Yes | Authenticate with provider |
| Admin Email | Yes | Create login account |
| Platform Name | No | Branding (defaults to "LaborForge") |
| Your Name | No | Personalize agent conversation |
| Purpose/Description | No | Context for agent recommendations |

---

## Integration Point: LandingPage.tsx

The current route structure:

```tsx
// App.tsx line 134
<Route path="/" element={<LandingPage />} />
```

The simplest integration is a **conditional render in LandingPage**:

```tsx
// LandingPage.tsx
function LandingPage() {
  const { data: setupStatus, isLoading } = useSetupStatus();

  if (isLoading) return <LoadingScreen />;

  // Show setup wizard instead of marketing page
  if (setupStatus?.needs_setup) {
    return <SetupWizard setupStatus={setupStatus} />;
  }

  // Normal marketing landing page
  return <MarketingLandingPage />;
}
```

This keeps routing simple and puts the logic where it belongs.

---

## File Structure

```
frontend/src/
├── pages/
│   ├── LandingPage.tsx          # Modified to check setup status
│   └── setup/
│       ├── SetupWizard.tsx      # Main setup wizard component
│       ├── ProviderStep.tsx     # LLM provider selection + key
│       ├── IdentityStep.tsx     # Platform name, admin email
│       └── SetupComplete.tsx    # Success state with redirect
│
├── hooks/
│   └── useSetupStatus.ts        # React Query hook for /api/setup/status
│
├── api/
│   └── setup.ts                 # Setup-related API calls
│
└── types/
    └── setup.ts                 # Setup types (matches backend)
```

---

## API Contract

### GET /api/setup/status

```typescript
interface SetupStatus {
  state: 'fresh' | 'bootstrapped' | 'configured' | 'operational';
  needs_setup: boolean;
  checks: Array<{
    name: string;
    passed: boolean;
    details?: string;
  }>;
  recommendations: string[];
  details: {
    table_count?: number;
    ecosystem_count?: number;
    agent_count?: number;
    llm_providers?: string[];
  };
}
```

### POST /api/setup/bootstrap

```typescript
interface BootstrapRequest {
  platform_name: string;
  admin_email: string;
  admin_name?: string;
  llm_provider: 'openai' | 'anthropic' | 'openrouter' | 'google' | 'ollama';
  api_key: string;
  purpose?: string;  // Context for Admin Agent
}

interface BootstrapResponse {
  success: boolean;
  state: SetupStatus['state'];
  admin_user_id?: number;
  admin_agent_id?: number;
  error?: string;
}
```

### POST /api/setup/validate-key

```typescript
interface ValidateKeyRequest {
  provider: string;
  api_key: string;
}

interface ValidateKeyResponse {
  valid: boolean;
  provider_name?: string;
  error?: string;
}
```

---

## Next Steps

1. **Create SetupPage component** - Single page with provider/key focus
2. **Add bootstrap endpoint** - `/api/setup/bootstrap` that runs seed
3. **Integrate in App.tsx** - Check setup status on load
4. **Test flow** - Fresh install → setup → dashboard
