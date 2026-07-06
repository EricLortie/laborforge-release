# Live2D Avatar API Specification

**Version**: 0.1.0  
**Last Updated**: 2025-10-30

---

## 📋 Overview

This document specifies all API endpoints for Live2D avatar management in LaborForge.

**Base URL**: `/api/agents/{agent_id}/avatar`

**Authentication**: All endpoints require Bearer token authentication with ecosystem membership.

**Headers**:
```
Authorization: Bearer {token}
X-Ecosystem-ID: {ecosystem_id}
Content-Type: application/json
```

---

## 🔐 Authentication & Authorization

### Access Rules

1. **Agent Access**: User must be member of agent's ecosystem
2. **System Agents**: Accessible to all ecosystems (read-only)
3. **Avatar Upload**: Requires `can_edit_agents` permission
4. **Avatar Generation**: Requires sufficient ecosystem budget
5. **Self-Design**: Agent must have `avatar_self_design` capability enabled

---

## 📚 Endpoints

### 1. Get Agent Avatar

```http
GET /api/agents/{agent_id}/avatar
```

**Description**: Retrieve agent's current active avatar configuration.

**Parameters**:
- `agent_id` (path, integer, required): Agent ID

**Response** (200 OK):
```json
{
  "avatar_enabled": true,
  "avatar_id": 123,
  "model_url": "https://cdn.laborforge.com/avatars/ecosystem-1/agents/agent-5/model.json",
  "thumbnail_url": "https://cdn.laborforge.com/avatars/ecosystem-1/agents/agent-5/thumbnail.png",
  "avatar_config": {
    "model_url": "...",
    "texture_url": "...",
    "expressions": {
      "neutral": "exp_neutral",
      "happy": "exp_smile",
      "sad": "exp_sad",
      "angry": "exp_angry",
      "surprised": "exp_surprised",
      "thinking": "exp_thinking"
    },
    "lip_sync": {
      "enabled": true,
      "viseme_mapping": {
        "A": "mouth_a",
        "E": "mouth_e",
        "I": "mouth_i",
        "O": "mouth_o",
        "U": "mouth_u"
      },
      "smoothing": 0.3
    },
    "idle_animation": {
      "enabled": true,
      "blink_interval_ms": 3000,
      "breathing_speed": 1.0
    },
    "position": {
      "x": 0,
      "y": 0,
      "scale": 1.0
    }
  },
  "processing_status": "ready",
  "designed_by_agent": false,
  "design_iteration": 1,
  "created_at": "2025-10-30T12:00:00Z",
  "updated_at": "2025-10-30T12:00:00Z"
}
```

**Error Responses**:
- `404 Not Found`: Agent not found
- `403 Forbidden`: No access to ecosystem
- `404 Not Found`: No avatar configured (with message)

---

### 2. Upload Custom Avatar

```http
POST /api/agents/{agent_id}/avatar/upload
```

**Description**: Upload custom Live2D model files for agent.

**Content-Type**: `multipart/form-data`

**Form Data**:
- `model_file` (file, required): Live2D model.json file
- `texture_files[]` (files, optional): Texture image files (PNG/JPG)
- `config` (string, optional): JSON configuration string

**Example config**:
```json
{
  "expressions": {
    "neutral": "exp_00",
    "happy": "exp_01",
    "sad": "exp_02"
  },
  "lip_sync": {
    "enabled": true,
    "smoothing": 0.3
  },
  "position": {
    "scale": 1.2
  }
}
```

**Response** (200 OK):
```json
{
  "avatar_id": 124,
  "status": "ready",
  "message": "Avatar uploaded successfully",
  "model_url": "https://cdn.laborforge.com/avatars/ecosystem-1/agents/agent-5/model.json",
  "texture_urls": [
    "https://cdn.laborforge.com/avatars/ecosystem-1/agents/agent-5/textures/texture00.png"
  ]
}
```

**Error Responses**:
- `400 Bad Request`: Invalid file format or size
- `403 Forbidden`: No upload permission
- `402 Payment Required`: Storage quota exceeded
- `413 Payload Too Large`: File size exceeds limit

**File Validation**:
- Model file: `.json`, max 50MB
- Texture files: `.png`, `.jpg`, `.jpeg`, max 10MB each
- Total upload: max 100MB

---

### 3. Generate Avatar with AI

```http
POST /api/agents/{agent_id}/avatar/generate
```

**Description**: Generate avatar using AI image generation.

**Request Body**:
```json
{
  "generation_prompt": "A friendly cartoon robot with blue eyes and a warm smile, anime style",
  "provider": "stability_ai",
  "style": "anime",
  "include_agent_context": true,
  "designed_by_agent": false
}
```

**Request Schema**:
```typescript
{
  generation_prompt: string;        // Detailed description of desired avatar
  provider?: string;                // 'stability_ai', 'dalle', 'midjourney' (default: from ecosystem settings)
  style?: string;                   // 'anime', 'realistic', 'cartoon' (default: 'anime')
  include_agent_context?: boolean;  // Include agent persona in prompt (default: true)
  designed_by_agent?: boolean;      // Mark as agent-designed (default: false)
}
```

**Response** (202 Accepted):
```json
{
  "avatar_id": 125,
  "generation_job_id": "gen_abc123def456",
  "status": "processing",
  "estimated_completion_seconds": 120,
  "cost_estimate": 0.50,
  "message": "Avatar generation started. Poll status endpoint for updates."
}
```

**Error Responses**:
- `402 Payment Required`: Insufficient generation budget
- `403 Forbidden`: No generation permission
- `429 Too Many Requests`: Rate limit exceeded

---

### 4. Check Generation Status

```http
GET /api/agents/{agent_id}/avatar/generate/{job_id}
```

**Description**: Poll avatar generation job status.

**Parameters**:
- `agent_id` (path, integer, required): Agent ID
- `job_id` (path, string, required): Generation job ID

**Response** (200 OK) - Processing:
```json
{
  "job_id": "gen_abc123def456",
  "status": "processing",
  "progress": 45,
  "message": "Generating character image..."
}
```

**Response** (200 OK) - Completed:
```json
{
  "job_id": "gen_abc123def456",
  "status": "completed",
  "avatar_id": 125,
  "result": {
    "image_url": "https://cdn.laborforge.com/generations/abc123.png",
    "model_url": "https://cdn.laborforge.com/avatars/ecosystem-1/agents/agent-5/model.json",
    "thumbnail_url": "https://cdn.laborforge.com/avatars/ecosystem-1/agents/agent-5/thumbnail.png"
  },
  "cost": 0.48,
  "generation_time_seconds": 87
}
```

**Response** (200 OK) - Failed:
```json
{
  "job_id": "gen_abc123def456",
  "status": "failed",
  "error": "Image generation API returned error: insufficient credits",
  "message": "Avatar generation failed. Please try again or contact support."
}
```

**Status Values**:
- `pending`: Job queued
- `processing`: Generation in progress
- `completed`: Successfully generated
- `failed`: Generation failed

---

### 5. Agent Self-Design

```http
POST /api/agents/{agent_id}/avatar/self-design
```

**Description**: Agent designs its own avatar using LLM analysis of its persona.

**Request Body**:
```json
{
  "conversation_id": 456,
  "use_persona": true,
  "style_preferences": ["anime", "professional", "friendly"],
  "approval_required": false
}
```

**Request Schema**:
```typescript
{
  conversation_id?: number;          // Use conversation context (optional)
  use_persona?: boolean;             // Include agent persona (default: true)
  style_preferences?: string[];      // Style hints (default: ['anime', 'friendly'])
  approval_required?: boolean;       // Wait for user approval (default: false)
}
```

**Response** (202 Accepted) - No Approval Required:
```json
{
  "status": "processing",
  "avatar_id": 126,
  "generation_job_id": "gen_xyz789",
  "design": {
    "design_description": "As a technical assistant, I should appear professional yet approachable. A human-like figure in business casual attire with glasses, conveying intelligence and trustworthiness. Blue color scheme to represent reliability and calm.",
    "reasoning": "My role involves helping users with complex technical tasks, so I need to appear competent but not intimidating. The business casual style reflects professionalism without being overly formal, and the glasses add an intellectual touch.",
    "generation_prompt": "Professional male character, anime style, wearing business casual attire (shirt and slacks), wire-rimmed glasses, short neat hair, friendly smile, blue color palette, standing pose, clean white background, high quality character art",
    "style": "anime",
    "color_palette": ["#3B82F6", "#1E40AF", "#FFFFFF"]
  },
  "estimated_completion_seconds": 120
}
```

**Response** (200 OK) - Approval Required:
```json
{
  "status": "pending_approval",
  "avatar_id": null,
  "design": {
    "design_description": "...",
    "reasoning": "...",
    "generation_prompt": "...",
    "style": "anime",
    "color_palette": ["#3B82F6", "#1E40AF", "#FFFFFF"]
  },
  "preview_url": null,
  "approval_token": "apv_token123",
  "message": "Agent has designed its avatar. Please review and approve."
}
```

**Error Responses**:
- `402 Payment Required`: Insufficient generation budget
- `403 Forbidden`: Agent lacks self-design capability
- `500 Internal Server Error`: LLM generation failed

---

### 6. Approve Agent Self-Design

```http
POST /api/agents/{agent_id}/avatar/approve-design
```

**Description**: Approve or reject agent's self-designed avatar.

**Request Body**:
```json
{
  "approval_token": "apv_token123",
  "approved": true,
  "feedback": "Great design! The colors match your personality perfectly."
}
```

**Response** (202 Accepted):
```json
{
  "status": "processing",
  "avatar_id": 127,
  "generation_job_id": "gen_approved456",
  "message": "Design approved. Generation started."
}
```

**Response** (200 OK) - Rejected:
```json
{
  "status": "rejected",
  "message": "Design rejected. Please try again with different parameters."
}
```

---

### 7. Update Avatar Configuration

```http
PUT /api/agents/{agent_id}/avatar/{avatar_id}
```

**Description**: Update avatar configuration (expressions, lip-sync, etc.).

**Request Body**:
```json
{
  "avatar_config": {
    "expressions": {
      "neutral": "exp_00",
      "happy": "exp_01",
      "sad": "exp_02",
      "angry": "exp_03",
      "surprised": "exp_04",
      "thinking": "exp_05"
    },
    "lip_sync": {
      "enabled": true,
      "viseme_mapping": {
        "A": "mouth_a",
        "E": "mouth_e",
        "I": "mouth_i",
        "O": "mouth_o",
        "U": "mouth_u"
      },
      "smoothing": 0.4
    },
    "idle_animation": {
      "enabled": true,
      "blink_interval_ms": 2500,
      "breathing_speed": 1.2
    },
    "position": {
      "x": 10,
      "y": -20,
      "scale": 1.1
    }
  },
  "is_active": true
}
```

**Response** (200 OK):
```json
{
  "avatar_id": 123,
  "message": "Avatar configuration updated successfully",
  "updated_at": "2025-10-30T15:30:00Z"
}
```

**Error Responses**:
- `400 Bad Request`: Invalid configuration
- `404 Not Found`: Avatar not found
- `403 Forbidden`: No edit permission

---

### 8. List Avatar History

```http
GET /api/agents/{agent_id}/avatar/history
```

**Description**: List all avatars for agent (version history).

**Query Parameters**:
- `limit` (integer, optional): Results per page (default: 10)
- `offset` (integer, optional): Pagination offset (default: 0)
- `include_inactive` (boolean, optional): Include inactive avatars (default: true)

**Response** (200 OK):
```json
{
  "avatars": [
    {
      "id": 125,
      "is_active": true,
      "design_type": "ai_generated",
      "designed_by_agent": true,
      "thumbnail_url": "...",
      "design_iteration": 3,
      "created_at": "2025-10-30T15:00:00Z"
    },
    {
      "id": 124,
      "is_active": false,
      "design_type": "user_uploaded",
      "designed_by_agent": false,
      "thumbnail_url": "...",
      "design_iteration": 2,
      "created_at": "2025-10-29T10:00:00Z"
    }
  ],
  "total": 5,
  "limit": 10,
  "offset": 0
}
```

---

### 9. Delete Avatar

```http
DELETE /api/agents/{agent_id}/avatar/{avatar_id}
```

**Description**: Delete avatar (soft delete if active).

**Response** (200 OK):
```json
{
  "message": "Avatar deleted successfully",
  "avatar_id": 123
}
```

**Notes**:
- Active avatars are soft-deleted (marked inactive)
- Inactive avatars can be permanently deleted
- Files are removed from storage after 30 days

---

### 10. Get Ecosystem Avatar Library

```http
GET /api/ecosystems/{ecosystem_id}/avatar-library
```

**Description**: List avatars in ecosystem library.

**Query Parameters**:
- `tags` (string[], optional): Filter by tags
- `limit` (integer, optional): Results per page (default: 20)
- `offset` (integer, optional): Pagination offset (default: 0)

**Response** (200 OK):
```json
{
  "avatars": [
    {
      "id": 1,
      "name": "Default Assistant",
      "description": "Friendly professional assistant avatar",
      "thumbnail_url": "...",
      "tags": ["professional", "neutral", "business"],
      "usage_count": 15,
      "is_public": false,
      "created_at": "2025-10-01T00:00:00Z"
    },
    {
      "id": 2,
      "name": "Tech Support Bot",
      "description": "Technical support specialist avatar",
      "thumbnail_url": "...",
      "tags": ["technical", "friendly", "modern"],
      "usage_count": 8,
      "is_public": true,
      "created_at": "2025-10-15T00:00:00Z"
    }
  ],
  "total": 12,
  "limit": 20,
  "offset": 0
}
```

---

### 11. Apply Library Avatar to Agent

```http
POST /api/ecosystems/{ecosystem_id}/avatar-library/{library_id}/apply
```

**Description**: Apply avatar from library to specific agent.

**Request Body**:
```json
{
  "agent_id": 123,
  "customize_config": {
    "position": {
      "scale": 1.2
    }
  }
}
```

**Response** (200 OK):
```json
{
  "avatar_id": 128,
  "message": "Library avatar applied to agent successfully",
  "agent_id": 123,
  "library_avatar_id": 1
}
```

**Notes**:
- Creates a copy of the library avatar
- Agent can customize without affecting library original

---

### 12. Add Avatar to Library

```http
POST /api/ecosystems/{ecosystem_id}/avatar-library
```

**Description**: Add agent's avatar to ecosystem library.

**Request Body**:
```json
{
  "agent_id": 123,
  "avatar_id": 125,
  "name": "My Custom Avatar",
  "description": "Professional assistant with blue theme",
  "tags": ["professional", "blue", "friendly"],
  "is_public": false
}
```

**Response** (201 Created):
```json
{
  "library_id": 15,
  "message": "Avatar added to library successfully",
  "usage_count": 0
}
```

---

## 🔄 WebSocket Events

For real-time avatar updates during chat:

### Connection

```javascript
const ws = new WebSocket(`wss://api.laborforge.com/ws/avatar/${agentId}`);
```

### Events

#### Expression Change
```json
{
  "type": "avatar_expression",
  "expression": "thinking",
  "timestamp": "2025-10-30T15:30:00Z"
}
```

#### Lip-Sync Data
```json
{
  "type": "avatar_lip_sync",
  "viseme": "A",
  "duration_ms": 50,
  "intensity": 0.8
}
```

#### Processing Status
```json
{
  "type": "avatar_processing",
  "status": "generating_image",
  "progress": 45
}
```

---

## 💰 Cost Tracking

### Get Generation Costs

```http
GET /api/ecosystems/{ecosystem_id}/avatar-costs
```

**Query Parameters**:
- `start_date` (string, optional): Start date (ISO 8601)
- `end_date` (string, optional): End date (ISO 8601)
- `agent_id` (integer, optional): Filter by agent

**Response** (200 OK):
```json
{
  "total_cost": 25.50,
  "budget_limit": 100.00,
  "budget_remaining": 74.50,
  "costs": [
    {
      "id": 1,
      "agent_id": 123,
      "agent_name": "Support Bot",
      "provider": "stability_ai",
      "operation": "image_generation",
      "cost_usd": 0.48,
      "created_at": "2025-10-30T12:00:00Z"
    },
    {
      "id": 2,
      "agent_id": 123,
      "agent_name": "Support Bot",
      "provider": "live2d_converter",
      "operation": "model_conversion",
      "cost_usd": 0.25,
      "created_at": "2025-10-30T12:02:00Z"
    }
  ],
  "period": {
    "start": "2025-10-01T00:00:00Z",
    "end": "2025-10-31T23:59:59Z"
  }
}
```

---

## 📊 Analytics

### Get Avatar Usage Statistics

```http
GET /api/agents/{agent_id}/avatar/analytics
```

**Query Parameters**:
- `period` (string, optional): 'day', 'week', 'month' (default: 'week')

**Response** (200 OK):
```json
{
  "avatar_id": 123,
  "period": "week",
  "metrics": {
    "total_views": 1250,
    "total_voice_sessions": 87,
    "avg_session_duration_seconds": 324,
    "avg_load_time_ms": 1820,
    "avg_fps": 45.3,
    "avatar_enabled_percentage": 78.5
  },
  "daily_breakdown": [
    {
      "date": "2025-10-24",
      "views": 180,
      "voice_sessions": 12
    },
    {
      "date": "2025-10-25",
      "views": 195,
      "voice_sessions": 14
    }
  ]
}
```

---

## 🔒 Rate Limits

| Endpoint | Rate Limit | Window |
|----------|-----------|--------|
| GET endpoints | 100 requests | 1 minute |
| Upload avatar | 5 uploads | 1 hour |
| Generate avatar | 10 generations | 1 day |
| Agent self-design | 3 requests | 1 day |
| Update config | 20 updates | 1 minute |

**Rate Limit Headers**:
```
X-RateLimit-Limit: 100
X-RateLimit-Remaining: 87
X-RateLimit-Reset: 1698768000
```

---

## 🐛 Error Codes

| Code | Message | Description |
|------|---------|-------------|
| `AVATAR_NOT_FOUND` | Avatar not found | Avatar ID does not exist |
| `AVATAR_UPLOAD_FAILED` | Avatar upload failed | File upload error |
| `AVATAR_GENERATION_FAILED` | Generation failed | AI generation error |
| `BUDGET_EXCEEDED` | Budget exceeded | Insufficient funds |
| `INVALID_AVATAR_CONFIG` | Invalid configuration | Config validation failed |
| `RATE_LIMIT_EXCEEDED` | Rate limit exceeded | Too many requests |
| `UNSUPPORTED_FILE_TYPE` | Unsupported file type | Invalid file format |
| `FILE_TOO_LARGE` | File too large | Exceeds size limit |
| `AGENT_NOT_FOUND` | Agent not found | Agent ID does not exist |
| `ACCESS_DENIED` | Access denied | No permission |

---

## 📖 Example Usage

### Complete Workflow: Agent Self-Design

```javascript
// 1. Initiate self-design
const response = await fetch('/api/agents/123/avatar/self-design', {
  method: 'POST',
  headers: {
    'Authorization': `Bearer ${token}`,
    'Content-Type': 'application/json',
    'X-Ecosystem-ID': '5'
  },
  body: JSON.stringify({
    use_persona: true,
    style_preferences: ['anime', 'professional'],
    approval_required: false
  })
});

const { generation_job_id, avatar_id } = await response.json();

// 2. Poll for completion
const pollStatus = async () => {
  const statusResponse = await fetch(
    `/api/agents/123/avatar/generate/${generation_job_id}`,
    { headers: { Authorization: `Bearer ${token}` } }
  );
  
  const status = await statusResponse.json();
  
  if (status.status === 'completed') {
    console.log('Avatar ready!', status.result);
    return status;
  } else if (status.status === 'failed') {
    throw new Error(status.error);
  } else {
    // Still processing, poll again
    setTimeout(pollStatus, 5000);
  }
};

await pollStatus();

// 3. Load avatar in UI
const Live2DAvatarCanvas = ({ agentId }) => {
  const [avatarConfig, setAvatarConfig] = useState(null);
  
  useEffect(() => {
    fetch(`/api/agents/${agentId}/avatar`)
      .then(r => r.json())
      .then(data => setAvatarConfig(data.avatar_config));
  }, [agentId]);
  
  if (!avatarConfig) return <Loading />;
  
  return <Live2DCanvas config={avatarConfig} />;
};
```

---

**Related Documentation**:
- Implementation Guide: `LIVE2D_TECHNICAL_IMPLEMENTATION.md`
- Feature Map: `LIVE2D_AVATAR_INTEGRATION_MAP.md`
- Database Schema: See migration files

