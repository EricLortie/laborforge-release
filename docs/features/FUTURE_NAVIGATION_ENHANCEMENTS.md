# Future Navigation Enhancements - Development Tasks

**Status**: Planning Phase  
**Priority**: Post-MVP Launch  
**Complexity**: High (Multi-tenant, Role-based, Distributed Architecture)

---

## Overview

These enhancements were identified during the navigation restructuring analysis but require significant architectural work due to the multi-tenant, role-based nature of LaborForge. Each feature must respect:

- **Multi-tenancy**: Ecosystem isolation and cross-ecosystem access
- **Role-based access**: User, Admin, Superadmin permissions
- **Privacy controls**: Granular visibility configuration
- **Distributed data**: Content across multiple modules (agents, conversations, content, workflows, tasks, etc.)
- **Real-time updates**: Live notifications and search indexing
- **Performance**: Fast search, efficient notifications, minimal overhead

---

## Task 1: User Profile Page Enhancement

**Priority**: HIGH  
**Complexity**: MEDIUM  
**Estimated Effort**: 2-3 days (reduced from 3-5 days due to existing implementation)  
**Dependencies**: Settings system, OAuth2, API keys management, privacy controls

### 1.1 Overview

**⚠️ EXISTING PAGE**: A user profile page already exists at `/ecosystem/:slug/settings/profile` (component: `UserProfileTab.tsx`). This task is about ENHANCING the existing page, not creating a new one.

**Key Insight**: The existing implementation covers ~60% of the planned functionality, including the core profile management, preferences, and basic API key management. The remaining work focuses on security enhancements (password change, session management, 2FA), avatar management, and ecosystem management features.

**Decision Point**: Should this page be moved out of `/settings` to a top-level `/profile` route, or keep it nested under settings? 
- **Option A**: Keep at `/ecosystem/:slug/settings/profile` (minimal disruption)
- **Option B**: Move to `/ecosystem/:slug/profile` (more discoverable, standard pattern)
- **Recommendation**: **Option A** - Keep it under settings for consistency, add "Profile" link to user menu dropdown for quick access

**Current Features** (Already Implemented):
- ✅ Personal information (first name, last name, bio)
- ✅ Theme preferences (light/dark/auto)
- ✅ Language preferences
- ✅ Timezone settings
- ✅ Notification preferences (email, push, task updates)
- ✅ Privacy settings (profile_public, activity_visible, data_analytics)
- ✅ API key management (generate/view/regenerate) - Superuser only
- ✅ Account information (username, email, created_at, last_login, status) - Superuser only
- ✅ Edit/save functionality with validation

**Missing Features** (To Be Added):
- ❌ Password change functionality
- ❌ Avatar upload/management
- ❌ API key usage statistics
- ❌ API key scopes/permissions
- ❌ Ecosystem memberships list
- ❌ Leave ecosystem functionality
- ❌ Session management (active sessions, device info, revoke)
- ❌ OAuth2 account linking
- ❌ Email verification status
- ❌ Two-factor authentication (2FA)
- ❌ Export user data (GDPR compliance)
- ❌ Delete account option

### 1.2 Scope

#### Enhancement Tasks

**Phase 1: Security & Authentication (HIGH Priority)**
- **Password Change**
  - Add password change form
  - Current password validation
  - Password strength indicator
  - Confirmation field
  - Force logout on password change
  
- **Session Management**
  - List active sessions
  - Device/browser info display
  - Last activity timestamp
  - Revoke session option
  - Current session indicator

- **Two-Factor Authentication**
  - Enable/disable 2FA
  - QR code generation
  - Backup codes
  - Recovery options

**Phase 2: Avatar & Personalization (MEDIUM Priority)**
- **Avatar Management**
  - Upload avatar image
  - **Multi-Tenancy**: Use primary ecosystem's file storage provider
  - Crop/resize functionality (client-side)
  - Use gravatar option (fallback to gravatar.com)
  - Remove avatar option (delete from storage provider)
  - Preview before save
  - Image validation (size, format, dimensions)
  - Auto-generate avatar from initials (fallback)
  
  **Implementation Notes**:
  - Determine primary ecosystem: First ecosystem user joined, or configurable
  - Query ecosystem's storage provider settings
  - Use same storage system as ecosystem content (S3, Azure, GCS, MinIO, local)
  - Store avatar URL in `users.avatar_url`
  - Path format: `avatars/{user_id}/{timestamp}.{ext}`
  - Max size: 5MB
  - Allowed formats: jpg, png, gif, webp
  - Auto-resize to 256x256 (profile), 512x512 (high-res)

- **Profile Customization**
  - Bio with markdown support
  - Social links (GitHub, Twitter, LinkedIn)
  - Website/portfolio link
  - Public profile URL

**Phase 3: API Keys Enhancement (MEDIUM Priority)**
- **Enhanced API Key Management**
  - Usage statistics per key
  - Request count tracking
  - Last used endpoint
  - Scope/permissions UI (read, write, admin)
  - Expiration date configuration
  - Key naming/labeling
  - Revoke individual keys
  - Rate limit display

**Phase 4: Ecosystem Management (LOW Priority)**
- **Ecosystem Memberships**
  - List all ecosystems user belongs to
  - Role in each ecosystem
  - Join date
  - Leave ecosystem button (with confirmation)
  - Pending invitations
  - Accept/decline invitations

**Phase 5: Data Privacy & Compliance (LOW Priority)**
- **Data Management**
  - Export user data (JSON)
  - Download conversation history
  - Clear activity history
  - Delete account (with confirmation)
  - GDPR compliance tools

- **OAuth2 Account Linking**
  - Link Google account
  - Link GitHub account
  - Link Microsoft account
  - Unlink accounts
  - Primary account selection

#### Backend API Endpoints

**Already Implemented** (via `UserProfileTab.tsx`):
```python
# Profile Management (Partially Implemented)
GET    /api/users/{user_id}/profile             # NEEDS: Create dedicated endpoint
PUT    /api/users/{user_id}/profile             # EXISTS: Updates profile data

# API Keys (Superuser Only, Partially Implemented)
POST   /api/users/{user_id}/generate-api-key    # EXISTS: Generates new API key
GET    /api/user/api-keys                        # NEEDS: List all keys
DELETE /api/user/api-keys/{key_id}               # NEEDS: Revoke specific key

# Privacy Settings (Partially Implemented via profile update)
# Currently handled as part of profile PUT, needs dedicated endpoints

# Ecosystem Memberships (Partially Implemented)
GET    /api/ecosystems                           # EXISTS: Lists user's ecosystems
```

**To Be Implemented**:
```python
# Password Management
POST   /api/user/change-password                 # Change password (current + new)
POST   /api/user/forgot-password                 # Initiate password reset
POST   /api/user/reset-password                  # Complete password reset

# Avatar Management
POST   /api/user/upload-avatar                   # Upload avatar image
DELETE /api/user/avatar                          # Remove avatar

# Multi-Tenant Avatar Storage Logic:
# 1. Get user's primary ecosystem (first ecosystem joined or user.primary_ecosystem_id)
# 2. Query ecosystem's storage provider settings (from ProviderModel)
# 3. Use StorageProviderFactory to get provider instance
# 4. Upload to provider with path: avatars/{user_id}/{timestamp}.{ext}
# 5. Store returned URL in user.avatar_url
# 6. On delete: remove from storage provider, set avatar_url to NULL

# API Keys Enhancement
GET    /api/user/api-keys                        # List user's API keys
POST   /api/user/api-keys                        # Generate new API key (with config)
DELETE /api/user/api-keys/{key_id}               # Revoke API key
GET    /api/user/api-keys/{key_id}/usage         # Get usage stats
PUT    /api/user/api-keys/{key_id}               # Update key settings

# Session Management
GET    /api/user/sessions                        # List active sessions
DELETE /api/user/sessions/{session_id}           # Revoke session
DELETE /api/user/sessions/all                    # Revoke all sessions (except current)

# Two-Factor Authentication
GET    /api/user/2fa/status                      # Get 2FA status
POST   /api/user/2fa/enable                      # Enable 2FA (returns QR code)
POST   /api/user/2fa/verify                      # Verify 2FA code
POST   /api/user/2fa/disable                     # Disable 2FA
GET    /api/user/2fa/backup-codes                # Get backup codes
POST   /api/user/2fa/regenerate-backup-codes     # Regenerate backup codes

# Ecosystem Management
DELETE /api/user/ecosystems/{ecosystem_id}       # Leave ecosystem
GET    /api/user/invitations                     # List pending invitations
POST   /api/user/invitations/{invite_id}/accept  # Accept invitation
POST   /api/user/invitations/{invite_id}/decline # Decline invitation

# Privacy & Data Export
GET    /api/user/privacy                         # Get privacy settings
PUT    /api/user/privacy                         # Update privacy settings
GET    /api/user/data-export                     # Export user data (GDPR)
POST   /api/user/data-export/request             # Request data export
DELETE /api/user/account                         # Delete account

# OAuth2 Account Linking
GET    /api/user/oauth/linked-accounts           # List linked OAuth accounts
POST   /api/user/oauth/link/{provider}           # Link OAuth account
DELETE /api/user/oauth/unlink/{provider}         # Unlink OAuth account
```

#### Database Schema Changes

**Already Exists in `users` table** (check `modules/models.py`):
```python
# From UserProfileTab.tsx usage, these fields likely exist:
- first_name
- last_name
- bio
- timezone
- language_preference
- ui_theme
- notification_preferences (JSONB)
- privacy_settings (JSONB)
- api_key
- is_superuser
- is_active
- created_at
- last_login_at
- login_count
- avatar_url (may or may not exist)
```

**To Be Added/Verified**:

```sql
-- User profile extensions (verify which exist, add missing ones)
ALTER TABLE users ADD COLUMN IF NOT EXISTS avatar_url VARCHAR(500);
ALTER TABLE users ADD COLUMN IF NOT EXISTS primary_ecosystem_id INTEGER REFERENCES ecosystems(id);
ALTER TABLE users ADD COLUMN IF NOT EXISTS password_changed_at TIMESTAMP;
ALTER TABLE users ADD COLUMN IF NOT EXISTS two_factor_enabled BOOLEAN DEFAULT FALSE;
ALTER TABLE users ADD COLUMN IF NOT EXISTS two_factor_secret VARCHAR(255);
ALTER TABLE users ADD COLUMN IF NOT EXISTS backup_codes JSONB;

-- Index for primary ecosystem lookup
CREATE INDEX IF NOT EXISTS idx_users_primary_ecosystem ON users(primary_ecosystem_id);

-- Avatar Storage Notes:
-- - Use primary_ecosystem_id to determine storage provider
-- - If NULL, use first ecosystem from ecosystem_members (ORDER BY joined_at ASC LIMIT 1)
-- - Avatar path format: avatars/{user_id}/{timestamp}.{ext}
-- - Stored in same storage system as ecosystem content (multi-tenant isolation)
ALTER TABLE users ADD COLUMN locale VARCHAR(10) DEFAULT 'en-US';
ALTER TABLE users ADD COLUMN theme_preference VARCHAR(20) DEFAULT 'light';

-- API Keys table
CREATE TABLE user_api_keys (
    id SERIAL PRIMARY KEY,
    user_id INTEGER REFERENCES users(id) ON DELETE CASCADE,
    key_hash VARCHAR(255) NOT NULL,
    key_prefix VARCHAR(20) NOT NULL,  -- First 8 chars for display
    name VARCHAR(100) NOT NULL,
    scopes JSONB DEFAULT '[]',
    expires_at TIMESTAMP,
    last_used_at TIMESTAMP,
    created_at TIMESTAMP DEFAULT NOW(),
    is_active BOOLEAN DEFAULT TRUE,
    UNIQUE(key_hash)
);

-- Privacy settings table
CREATE TABLE user_privacy_settings (
    user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    profile_visibility VARCHAR(20) DEFAULT 'ecosystem',  -- public, private, ecosystem
    activity_visible BOOLEAN DEFAULT TRUE,
    agent_history_visible BOOLEAN DEFAULT TRUE,
    conversation_privacy_default VARCHAR(20) DEFAULT 'private',
    updated_at TIMESTAMP DEFAULT NOW()
);

-- Session tracking table
CREATE TABLE user_sessions (
    id SERIAL PRIMARY KEY,
    user_id INTEGER REFERENCES users(id) ON DELETE CASCADE,
    session_token_hash VARCHAR(255) NOT NULL,
    device_info JSONB,  -- browser, OS, device type
    ip_address VARCHAR(45),
    last_activity TIMESTAMP DEFAULT NOW(),
    created_at TIMESTAMP DEFAULT NOW(),
    expires_at TIMESTAMP,
    is_active BOOLEAN DEFAULT TRUE,
    UNIQUE(session_token_hash)
);

-- Notification preferences table
CREATE TABLE user_notification_preferences (
    user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    email_enabled BOOLEAN DEFAULT TRUE,
    in_app_enabled BOOLEAN DEFAULT TRUE,
    digest_frequency VARCHAR(20) DEFAULT 'immediate',  -- immediate, hourly, daily
    categories JSONB DEFAULT '{}',  -- per-category settings
    updated_at TIMESTAMP DEFAULT NOW()
);
```

### 1.3 Integration Points

#### With Existing Systems
- **Authentication**: JWT token management, session validation
- **Settings System**: Merge with ecosystem settings (user overrides ecosystem defaults)
- **Privacy System**: Integrate with Phase 1 privacy controls
- **OAuth2**: Link OAuth2 accounts (Google, GitHub, etc.)
- **Email System**: Email verification, password reset
- **Avatar Storage**: Use existing file storage providers (S3, local, etc.)

#### With Future Systems
- **Notifications** (Task 3): Notification preferences
- **Global Search** (Task 2): Profile searchability settings
- **Activity Feed**: User activity visibility

### 1.4 Security Considerations

- **API Key Security**:
  - Hash keys with bcrypt before storage
  - Only show full key once on creation
  - Display only prefix (first 8 chars) in UI
  - Rate limit key generation (max 10 active keys per user)
  - Audit log for key usage

- **Session Security**:
  - Secure session tokens (httpOnly cookies)
  - Session expiration (configurable, default 7 days)
  - IP-based anomaly detection
  - Device fingerprinting
  - Force logout on password change

- **Privacy Controls**:
  - Respect ecosystem-level privacy settings
  - Superadmin can override for moderation
  - Audit log for privacy setting changes

### 1.5 UI/UX Requirements

- **Profile Page Layout**:
  - Tabbed interface (Profile, Security, Privacy, Notifications, API Keys, Sessions)
  - Responsive design (mobile-friendly)
  - Real-time validation
  - Unsaved changes warning
  - Success/error toasts

- **Avatar Upload**:
  - Drag-and-drop or file picker
  - Image cropping tool
  - Max file size: 5MB
  - Supported formats: JPG, PNG, WebP
  - Automatic resizing (256x256)

- **API Key Management**:
  - Copy-to-clipboard for new keys
  - Expiration warnings
  - Usage graphs (requests per day)
  - Scope badges (read, write, admin)

### 1.6 Testing Requirements

- [ ] Unit tests for API key generation/validation
- [ ] Integration tests for profile updates
- [ ] Security tests for session management
- [ ] Privacy tests for visibility controls
- [ ] E2E tests for profile page workflows
- [ ] Performance tests for avatar upload

### 1.7 Documentation

- User guide: "Managing Your Profile"
- API documentation: Profile endpoints
- Security guide: API key best practices
- Privacy guide: Visibility settings

### 1.8 Rollout Plan

1. **Phase 1**: Basic profile page (name, email, avatar)
2. **Phase 2**: Security features (password change, sessions)
3. **Phase 3**: Privacy settings
4. **Phase 4**: API key management
5. **Phase 5**: Notification preferences (after Task 3)

---

## Task 2: Global Search (Cmd+K)

**Priority**: HIGH  
**Complexity**: VERY HIGH  
**Estimated Effort**: 1-2 weeks  
**Dependencies**: Search indexing, privacy system, multi-tenant filtering, real-time updates

### 2.1 Overview

A unified, fast, keyboard-driven search interface (Cmd/Ctrl+K) that searches across all data types (agents, conversations, content, workflows, tasks, users, ecosystems) with respect to multi-tenant isolation, role-based access, and granular privacy controls.

### 2.2 Scope

#### Frontend Components

- **Search Modal** (Cmd/Ctrl+K)
  - Instant open/close (< 100ms)
  - Fuzzy search with highlighting
  - Keyboard navigation (arrow keys, Enter, Esc)
  - Recent searches
  - Search filters (type, ecosystem, date range)
  - Result preview
  - Quick actions (open, edit, delete, share)

- **Search Results**
  - Grouped by type (Agents, Conversations, Content, etc.)
  - Relevance scoring
  - Snippet preview with highlights
  - Metadata (ecosystem, owner, last updated)
  - Icons and badges (public, private, shared)
  - Infinite scroll or pagination

- **Search Filters**
  - Type: All, Agents, Conversations, Content, Workflows, Tasks, Users
  - Ecosystem: Current, All My Ecosystems, Global (superadmin)
  - Date: Today, This Week, This Month, Custom Range
  - Owner: Me, Anyone
  - Status: Active, Archived, Deleted
  - Privacy: Public, Private, Shared

#### Backend Architecture

**Option A: PostgreSQL Full-Text Search** (Simpler, Good Enough)
```sql
-- Add tsvector columns to searchable tables
ALTER TABLE agents ADD COLUMN search_vector tsvector;
ALTER TABLE conversations ADD COLUMN search_vector tsvector;
ALTER TABLE content ADD COLUMN search_vector tsvector;
ALTER TABLE workflows ADD COLUMN search_vector tsvector;
ALTER TABLE tasks ADD COLUMN search_vector tsvector;

-- Create GIN indexes for fast search
CREATE INDEX agents_search_idx ON agents USING GIN(search_vector);
CREATE INDEX conversations_search_idx ON conversations USING GIN(search_vector);
CREATE INDEX content_search_idx ON content USING GIN(search_vector);
CREATE INDEX workflows_search_idx ON workflows USING GIN(search_vector);
CREATE INDEX tasks_search_idx ON tasks USING GIN(search_vector);

-- Update triggers to maintain search vectors
CREATE TRIGGER agents_search_update BEFORE INSERT OR UPDATE
ON agents FOR EACH ROW EXECUTE FUNCTION
tsvector_update_trigger(search_vector, 'pg_catalog.english', name, description, system_prompt);
```

**Option B: Elasticsearch/Meilisearch** (Better, More Scalable)
```python
# Meilisearch index configuration
{
    "uid": "laborforge_search",
    "primaryKey": "id",
    "searchableAttributes": [
        "name",
        "description",
        "content",
        "system_prompt",
        "message"
    ],
    "filterableAttributes": [
        "type",
        "ecosystem_id",
        "owner_id",
        "created_at",
        "is_public",
        "status"
    ],
    "sortableAttributes": [
        "created_at",
        "updated_at",
        "relevance"
    ],
    "rankingRules": [
        "words",
        "typo",
        "proximity",
        "attribute",
        "sort",
        "exactness"
    ],
    "typoTolerance": {
        "enabled": true,
        "minWordSizeForTypos": {
            "oneTypo": 4,
            "twoTypos": 8
        }
    }
}
```

#### API Endpoints

```python
# Unified search endpoint
GET /api/search
Query Parameters:
  - q: string (required) - search query
  - type: string[] (optional) - filter by types
  - ecosystem_id: int[] (optional) - filter by ecosystems
  - owner_id: int (optional) - filter by owner
  - date_from: datetime (optional)
  - date_to: datetime (optional)
  - is_public: bool (optional)
  - status: string (optional)
  - limit: int (default: 20, max: 100)
  - offset: int (default: 0)
  - sort: string (default: relevance) - relevance, date, name

Response:
{
    "results": [
        {
            "id": "agent_123",
            "type": "agent",
            "name": "Customer Support Agent",
            "snippet": "A helpful agent that handles customer inquiries...",
            "highlights": ["customer", "support"],
            "metadata": {
                "ecosystem_id": 1,
                "ecosystem_name": "Acme Corp",
                "owner_id": 5,
                "owner_name": "John Doe",
                "created_at": "2025-10-15T10:30:00Z",
                "updated_at": "2025-10-28T14:20:00Z",
                "is_public": false,
                "status": "active"
            },
            "actions": ["open", "edit", "share"],
            "url": "/ecosystem/acme/agent/customer-support"
        }
    ],
    "total": 156,
    "facets": {
        "type": {"agent": 45, "conversation": 78, "content": 33},
        "ecosystem": {"Acme Corp": 120, "Beta Inc": 36}
    },
    "query_time_ms": 12
}

# Recent searches
GET /api/search/recent
Response: Array of recent search queries with timestamps

# Search suggestions (autocomplete)
GET /api/search/suggestions?q={partial_query}
Response: Array of suggested queries

# Save search
POST /api/search/saved
Body: { "query": "...", "filters": {...}, "name": "..." }

# Get saved searches
GET /api/search/saved
```

#### Search Indexing Strategy

**Real-time Indexing**:
```python
# modules/services/search_indexing_service.py

class SearchIndexingService:
    """
    Service for indexing searchable content in real-time.
    Supports both PostgreSQL full-text search and Meilisearch.
    """
    
    def __init__(self, backend: str = "postgres"):
        self.backend = backend  # "postgres" or "meilisearch"
        if backend == "meilisearch":
            self.client = meilisearch.Client(...)
    
    async def index_agent(self, agent: Agent):
        """Index an agent for search."""
        document = {
            "id": f"agent_{agent.id}",
            "type": "agent",
            "name": agent.name,
            "description": agent.description,
            "system_prompt": agent.system_prompt,
            "ecosystem_id": agent.ecosystem_id,
            "owner_id": agent.created_by,
            "created_at": agent.created_at.isoformat(),
            "updated_at": agent.updated_at.isoformat(),
            "is_public": agent.is_public,
            "status": "active" if agent.is_active else "inactive"
        }
        
        if self.backend == "meilisearch":
            await self.client.index("laborforge_search").add_documents([document])
        else:
            # Update PostgreSQL search_vector
            agent.search_vector = func.to_tsvector(
                'english',
                f"{agent.name} {agent.description} {agent.system_prompt}"
            )
    
    async def index_conversation(self, conversation: Conversation):
        """Index a conversation for search."""
        # Similar implementation...
    
    async def index_content(self, content: Content):
        """Index content for search."""
        # Similar implementation...
    
    async def reindex_all(self):
        """Full reindex of all searchable content."""
        # Batch process all records
```

**Indexing Triggers**:
- On create: Index immediately
- On update: Reindex immediately
- On delete: Remove from index
- On privacy change: Update index visibility
- Bulk reindex: Scheduled task (nightly)

### 2.3 Multi-Tenant Filtering

**Access Control Logic**:
```python
def filter_search_results(user: User, results: List[SearchResult]) -> List[SearchResult]:
    """
    Filter search results based on user's access permissions.
    
    Rules:
    1. Superadmin: See everything
    2. Admin: See all in their ecosystems + public from others
    3. User: See own + public + shared with them
    4. Privacy: Respect granular privacy settings
    """
    
    if user.is_superadmin:
        return results
    
    user_ecosystem_ids = [m.ecosystem_id for m in user.memberships]
    
    filtered = []
    for result in results:
        # Public content: Always visible
        if result.is_public:
            filtered.append(result)
            continue
        
        # Content in user's ecosystems
        if result.ecosystem_id in user_ecosystem_ids:
            # Check role-based access
            membership = next(m for m in user.memberships if m.ecosystem_id == result.ecosystem_id)
            if membership.role in ['admin', 'member']:
                # Check granular privacy settings
                if check_privacy_access(user, result):
                    filtered.append(result)
            continue
        
        # Content shared with user
        if is_shared_with_user(user.id, result):
            filtered.append(result)
            continue
    
    return filtered
```

### 2.4 Privacy Integration

**Granular Privacy Checks**:
```python
def check_privacy_access(user: User, result: SearchResult) -> bool:
    """
    Check if user has access based on granular privacy settings.
    
    Privacy Levels:
    - public: Anyone can see
    - ecosystem: Only ecosystem members
    - private: Only owner
    - shared: Owner + specific users/roles
    - custom: Complex rules (future)
    """
    
    # Owner always has access
    if result.owner_id == user.id:
        return True
    
    # Get privacy settings for this resource
    privacy = get_privacy_settings(result.type, result.id)
    
    if privacy.level == "public":
        return True
    
    if privacy.level == "ecosystem":
        return user.id in get_ecosystem_member_ids(result.ecosystem_id)
    
    if privacy.level == "private":
        return False
    
    if privacy.level == "shared":
        return user.id in privacy.shared_with_user_ids
    
    # Custom rules (future)
    if privacy.level == "custom":
        return evaluate_custom_rules(user, result, privacy.rules)
    
    return False
```

### 2.5 Performance Optimization

**Caching Strategy**:
```python
# Cache search results for common queries
@cache(ttl=300)  # 5 minutes
async def search(query: str, filters: Dict) -> SearchResults:
    # Perform search
    pass

# Cache user's ecosystem memberships
@cache(ttl=3600)  # 1 hour
def get_user_ecosystem_ids(user_id: int) -> List[int]:
    pass

# Cache privacy settings
@cache(ttl=1800)  # 30 minutes
def get_privacy_settings(resource_type: str, resource_id: str) -> PrivacySettings:
    pass
```

**Query Optimization**:
- Use database indexes (GIN for PostgreSQL, native for Meilisearch)
- Limit result set (max 100 per page)
- Fetch only necessary fields
- Use connection pooling
- Implement query timeouts (max 5 seconds)

**Frontend Optimization**:
- Debounce search input (300ms)
- Show loading skeleton
- Infinite scroll (load more on scroll)
- Cache recent searches in localStorage
- Prefetch on hover (for quick actions)

### 2.6 UI/UX Requirements

**Search Modal**:
- Keyboard shortcut: Cmd/Ctrl+K (global)
- Instant open (< 100ms)
- Backdrop blur
- Focus trap (Esc to close)
- Keyboard navigation (Tab, Arrow keys)
- Enter to open first result
- Cmd+Enter to open in new tab

**Search Input**:
- Placeholder: "Search agents, conversations, content..."
- Clear button (X)
- Loading spinner
- Search icon
- Filter chips (removable)

**Results Display**:
- Group by type with headers
- Show max 5 per type, "Show more" button
- Result card:
  * Icon (type-specific)
  * Title (highlighted matches)
  * Snippet (2 lines, highlighted)
  * Metadata (ecosystem, owner, date)
  * Badges (public, shared, etc.)
  * Quick actions (hover)

**Empty States**:
- No results: "No results found for '{query}'"
- No recent searches: "Your recent searches will appear here"
- Error: "Search temporarily unavailable"

### 2.7 Testing Requirements

- [ ] Unit tests for search indexing
- [ ] Unit tests for access control filtering
- [ ] Unit tests for privacy checks
- [ ] Integration tests for search API
- [ ] Performance tests (search speed, indexing speed)
- [ ] Load tests (concurrent searches)
- [ ] E2E tests for search modal
- [ ] Accessibility tests (keyboard navigation, screen readers)

### 2.8 Documentation

- User guide: "Using Global Search"
- Developer guide: "Search Indexing Architecture"
- API documentation: Search endpoints
- Privacy guide: "How Search Respects Privacy"

### 2.9 Rollout Plan

1. **Phase 1**: Basic search (agents only, current ecosystem)
2. **Phase 2**: Multi-type search (agents, conversations, content)
3. **Phase 3**: Multi-ecosystem search (all user's ecosystems)
4. **Phase 4**: Advanced filters and sorting
5. **Phase 5**: Saved searches and suggestions
6. **Phase 6**: Global search for superadmins

---

## Task 3: Notifications System

**Priority**: MEDIUM  
**Complexity**: VERY HIGH  
**Estimated Effort**: 2-3 weeks  
**Dependencies**: Real-time infrastructure (WebSockets/SSE), email system, notification preferences, multi-tenant isolation

**📋 Implementation Guide**: See `docs/features/NOTIFICATION_SYSTEM_IMPLEMENTATION.md` for comprehensive, actionable implementation steps tied to existing code.

### 3.1 Overview

A comprehensive, real-time notification system that alerts users to important events (task completions, escalations, mentions, system alerts) across all ecosystems they belong to. Must support in-app notifications, email notifications, and push notifications (future) with granular control and multi-tenant isolation.

**Current Status**:
- ✅ Planning complete with detailed implementation guide
- ✅ Integration points identified with existing code
- ✅ Phase 1 ready: Database models and core service
- ⏳ Implementation pending

### 3.2 Gold Standard Requirements

Based on industry best practices (Slack, GitHub, Linear, Notion):

1. **Real-time Delivery**: < 1 second latency for in-app notifications
2. **Reliability**: 99.9% delivery rate, retry logic, dead letter queue
3. **Scalability**: Handle 10,000+ notifications/second
4. **Multi-channel**: In-app, email, push (future), SMS (future)
5. **Granular Control**: Per-category, per-ecosystem preferences
6. **Smart Batching**: Digest mode (hourly, daily) for non-urgent notifications
7. **Read/Unread Tracking**: Mark as read, mark all as read
8. **Notification History**: Searchable, filterable, exportable
9. **Action Buttons**: Quick actions (approve, dismiss, open)
10. **Grouping**: Stack similar notifications (e.g., "5 new messages")
11. **Priority Levels**: Critical, high, normal, low
12. **Muting**: Snooze, mute specific types, do not disturb mode
13. **Delivery Receipts**: Track when notification was seen
14. **Analytics**: Delivery rate, open rate, action rate

### 3.3 Notification Types

**System Notifications**:
- System maintenance scheduled
- System upgrade completed
- Security alert (suspicious activity)
- Quota warning (approaching limits)
- Billing alert (payment failed)

**Ecosystem Notifications**:
- Invited to ecosystem
- Role changed (promoted to admin)
- Ecosystem settings changed
- Ecosystem deleted/archived

**Agent Notifications**:
- Agent created/updated/deleted
- Agent mentioned you
- Agent escalated to you
- Agent performance issue

**Conversation Notifications**:
- New message in conversation
- Mentioned in conversation
- Conversation assigned to you
- Conversation resolved

**Task Notifications**:
- Task assigned to you
- Task completed
- Task failed
- Task approval required
- Task deadline approaching

**Workflow Notifications**:
- Workflow execution started
- Workflow execution completed
- Workflow execution failed
- Workflow approval required

**Content Notifications**:
- Document uploaded
- Document processing completed
- Document shared with you
- Document comment/mention

**Collaboration Notifications**:
- User mentioned you
- User shared resource with you
- User requested access
- User left comment

### 3.4 Architecture

**Option A: Custom Implementation**
```
┌─────────────┐
│   Event     │
│  Emitter    │ (Agent, Task, Workflow, etc.)
└──────┬──────┘
       │
       ▼
┌─────────────┐
│ Notification│
│   Service   │ (Create, Route, Filter)
└──────┬──────┘
       │
       ├──────────────┬──────────────┬──────────────┐
       ▼              ▼              ▼              ▼
┌──────────┐   ┌──────────┐   ┌──────────┐   ┌──────────┐
│ Database │   │WebSocket │   │  Email   │   │   Push   │
│  Queue   │   │ Delivery │   │ Delivery │   │ Delivery │
└──────────┘   └──────────┘   └──────────┘   └──────────┘
       │              │              │              │
       ▼              ▼              ▼              ▼
┌──────────┐   ┌──────────┐   ┌──────────┐   ┌──────────┐
│  Store   │   │ Frontend │   │   SMTP   │   │   FCM    │
└──────────┘   └──────────┘   └──────────┘   └──────────┘
```

**Option B: Third-Party Service (Recommended)**

Use **Novu** (open-source, self-hostable) or **Knock** (hosted):

**Why Novu**:
- ✅ Open-source (MIT license)
- ✅ Self-hostable (Docker)
- ✅ Multi-channel (in-app, email, push, SMS)
- ✅ Template management
- ✅ Workflow builder (visual)
- ✅ Subscriber management
- ✅ Preference center (built-in UI)
- ✅ Analytics dashboard
- ✅ Retry logic and DLQ
- ✅ TypeScript SDK
- ✅ React components (@novu/notification-center)
- ✅ Real-time via WebSockets
- ✅ Multi-tenancy support

**Novu Integration**:
```typescript
// Backend: Send notification
import { Novu } from '@novu/node';

const novu = new Novu(process.env.NOVU_API_KEY);

await novu.trigger('task-completed', {
  to: {
    subscriberId: user.id.toString(),
    email: user.email,
  },
  payload: {
    taskName: task.name,
    taskId: task.id,
    ecosystemName: ecosystem.name,
    completedAt: task.completed_at,
  },
  overrides: {
    email: {
      from: 'notifications@laborforge.ai',
    },
  },
  tenant: ecosystem.id.toString(),  // Multi-tenancy
});

// Frontend: Notification center
import { NovuProvider, PopoverNotificationCenter } from '@novu/notification-center';

function App() {
  return (
    <NovuProvider
      subscriberId={user.id.toString()}
      applicationIdentifier={process.env.NOVU_APP_ID}
      initialFetchingStrategy={{
        fetchNotifications: true,
        fetchUserPreferences: true,
      }}
    >
      <PopoverNotificationCenter colorScheme="light">
        {({ unseenCount }) => (
          <IconButton>
            <BellIcon />
            {unseenCount > 0 && <Badge>{unseenCount}</Badge>}
          </IconButton>
        )}
      </PopoverNotificationCenter>
    </NovuProvider>
  );
}
```

### 3.5 Database Schema (If Custom Implementation)

```sql
-- Notifications table
CREATE TABLE notifications (
    id SERIAL PRIMARY KEY,
    user_id INTEGER REFERENCES users(id) ON DELETE CASCADE,
    ecosystem_id INTEGER REFERENCES ecosystems(id) ON DELETE CASCADE,
    type VARCHAR(50) NOT NULL,  -- task_completed, agent_escalated, etc.
    category VARCHAR(50) NOT NULL,  -- system, agent, task, workflow, etc.
    priority VARCHAR(20) DEFAULT 'normal',  -- critical, high, normal, low
    title VARCHAR(255) NOT NULL,
    message TEXT NOT NULL,
    data JSONB DEFAULT '{}',  -- Additional context
    action_url VARCHAR(500),  -- Link to resource
    action_buttons JSONB DEFAULT '[]',  -- Quick actions
    is_read BOOLEAN DEFAULT FALSE,
    read_at TIMESTAMP,
    is_archived BOOLEAN DEFAULT FALSE,
    archived_at TIMESTAMP,
    created_at TIMESTAMP DEFAULT NOW(),
    expires_at TIMESTAMP,  -- Auto-delete after expiration
    INDEX idx_user_unread (user_id, is_read, created_at),
    INDEX idx_ecosystem (ecosystem_id, created_at),
    INDEX idx_type (type, created_at)
);

-- Notification delivery tracking
CREATE TABLE notification_deliveries (
    id SERIAL PRIMARY KEY,
    notification_id INTEGER REFERENCES notifications(id) ON DELETE CASCADE,
    channel VARCHAR(20) NOT NULL,  -- in_app, email, push, sms
    status VARCHAR(20) NOT NULL,  -- pending, sent, delivered, failed, bounced
    sent_at TIMESTAMP,
    delivered_at TIMESTAMP,
    opened_at TIMESTAMP,
    clicked_at TIMESTAMP,
    error_message TEXT,
    retry_count INTEGER DEFAULT 0,
    created_at TIMESTAMP DEFAULT NOW()
);

-- Notification preferences (per user, per ecosystem)
CREATE TABLE notification_preferences (
    id SERIAL PRIMARY KEY,
    user_id INTEGER REFERENCES users(id) ON DELETE CASCADE,
    ecosystem_id INTEGER REFERENCES ecosystems(id) ON DELETE CASCADE,
    category VARCHAR(50) NOT NULL,  -- system, agent, task, etc.
    in_app_enabled BOOLEAN DEFAULT TRUE,
    email_enabled BOOLEAN DEFAULT TRUE,
    push_enabled BOOLEAN DEFAULT FALSE,
    sms_enabled BOOLEAN DEFAULT FALSE,
    digest_mode VARCHAR(20) DEFAULT 'immediate',  -- immediate, hourly, daily
    muted_until TIMESTAMP,  -- Snooze
    created_at TIMESTAMP DEFAULT NOW(),
    updated_at TIMESTAMP DEFAULT NOW(),
    UNIQUE(user_id, ecosystem_id, category)
);

-- Notification templates
CREATE TABLE notification_templates (
    id SERIAL PRIMARY KEY,
    type VARCHAR(50) UNIQUE NOT NULL,
    name VARCHAR(100) NOT NULL,
    description TEXT,
    title_template VARCHAR(255) NOT NULL,
    message_template TEXT NOT NULL,
    email_subject_template VARCHAR(255),
    email_body_template TEXT,
    default_priority VARCHAR(20) DEFAULT 'normal',
    default_action_url VARCHAR(500),
    action_buttons JSONB DEFAULT '[]',
    created_at TIMESTAMP DEFAULT NOW(),
    updated_at TIMESTAMP DEFAULT NOW()
);
```

### 3.6 Backend Implementation

```python
# modules/services/notification_service.py

class NotificationService:
    """
    Service for creating and delivering notifications.
    Supports multiple channels and respects user preferences.
    """
    
    def __init__(self, use_novu: bool = True):
        self.use_novu = use_novu
        if use_novu:
            self.novu = Novu(api_key=settings.NOVU_API_KEY)
    
    async def notify(
        self,
        user_id: int,
        ecosystem_id: int,
        notification_type: str,
        title: str,
        message: str,
        data: Dict = None,
        action_url: str = None,
        action_buttons: List[Dict] = None,
        priority: str = "normal"
    ):
        """
        Send a notification to a user.
        Respects user's notification preferences.
        """
        
        # Check user preferences
        prefs = await self.get_user_preferences(user_id, ecosystem_id, notification_type)
        
        if not prefs.in_app_enabled and not prefs.email_enabled:
            logger.info(f"Notification {notification_type} disabled for user {user_id}")
            return
        
        # Check if user is in do-not-disturb mode
        if prefs.muted_until and prefs.muted_until > datetime.now():
            logger.info(f"User {user_id} is in DND mode until {prefs.muted_until}")
            return
        
        if self.use_novu:
            # Use Novu
            await self.novu.trigger(
                notification_type,
                to={
                    "subscriberId": str(user_id),
                    "email": await self.get_user_email(user_id),
                },
                payload={
                    "title": title,
                    "message": message,
                    "actionUrl": action_url,
                    "data": data or {},
                },
                tenant=str(ecosystem_id)
            )
        else:
            # Custom implementation
            notification = await self.create_notification(
                user_id=user_id,
                ecosystem_id=ecosystem_id,
                type=notification_type,
                title=title,
                message=message,
                data=data,
                action_url=action_url,
                action_buttons=action_buttons,
                priority=priority
            )
            
            # Deliver via channels
            if prefs.in_app_enabled:
                await self.deliver_in_app(notification)
            
            if prefs.email_enabled:
                if prefs.digest_mode == "immediate":
                    await self.deliver_email(notification)
                else:
                    await self.queue_for_digest(notification, prefs.digest_mode)
    
    async def notify_ecosystem(
        self,
        ecosystem_id: int,
        notification_type: str,
        title: str,
        message: str,
        role_filter: List[str] = None,
        **kwargs
    ):
        """
        Send notification to all users in an ecosystem.
        Optionally filter by role (admin, member).
        """
        users = await self.get_ecosystem_users(ecosystem_id, role_filter)
        
        for user in users:
            await self.notify(
                user_id=user.id,
                ecosystem_id=ecosystem_id,
                notification_type=notification_type,
                title=title,
                message=message,
                **kwargs
            )
    
    async def deliver_in_app(self, notification: Notification):
        """
        Deliver notification via WebSocket to connected clients.
        """
        await websocket_manager.send_to_user(
            user_id=notification.user_id,
            event="notification",
            data=notification.to_dict()
        )
    
    async def deliver_email(self, notification: Notification):
        """
        Deliver notification via email.
        """
        user = await self.get_user(notification.user_id)
        template = await self.get_email_template(notification.type)
        
        await email_service.send_email(
            to=user.email,
            subject=template.render_subject(notification.data),
            body=template.render_body(notification.data),
            html=True
        )
    
    async def mark_as_read(self, notification_id: int, user_id: int):
        """Mark notification as read."""
        # Update database
        # Send WebSocket event to update UI
    
    async def mark_all_as_read(self, user_id: int, ecosystem_id: int = None):
        """Mark all notifications as read."""
        # Update database
        # Send WebSocket event to update UI
    
    async def archive(self, notification_id: int, user_id: int):
        """Archive notification."""
        # Update database
    
    async def snooze(self, user_id: int, ecosystem_id: int, duration_hours: int):
        """Snooze notifications for a duration."""
        # Update preferences
```

### 3.7 Frontend Implementation

```typescript
// components/NotificationCenter.tsx

import { useState, useEffect } from 'react';
import { Badge, IconButton, Popover, List, ListItem, Typography, Button } from '@mui/material';
import { Notifications as BellIcon } from '@mui/icons-material';
import { useWebSocket } from '../hooks/useWebSocket';
import { api } from '../api';

interface Notification {
  id: number;
  type: string;
  category: string;
  priority: string;
  title: string;
  message: string;
  actionUrl?: string;
  actionButtons?: Array<{ label: string; action: string }>;
  isRead: boolean;
  createdAt: string;
}

export function NotificationCenter() {
  const [notifications, setNotifications] = useState<Notification[]>([]);
  const [unreadCount, setUnreadCount] = useState(0);
  const [anchorEl, setAnchorEl] = useState<null | HTMLElement>(null);
  const { subscribe } = useWebSocket();

  useEffect(() => {
    // Fetch initial notifications
    fetchNotifications();

    // Subscribe to real-time notifications
    const unsubscribe = subscribe('notification', (notification: Notification) => {
      setNotifications(prev => [notification, ...prev]);
      setUnreadCount(prev => prev + 1);
      
      // Show browser notification (if permitted)
      if (Notification.permission === 'granted') {
        new Notification(notification.title, {
          body: notification.message,
          icon: '/logo.png',
        });
      }
    });

    return () => unsubscribe();
  }, []);

  const fetchNotifications = async () => {
    const response = await api.get('/api/notifications', {
      params: { limit: 50, unread_only: false }
    });
    setNotifications(response.data.notifications);
    setUnreadCount(response.data.unread_count);
  };

  const markAsRead = async (notificationId: number) => {
    await api.post(`/api/notifications/${notificationId}/read`);
    setNotifications(prev =>
      prev.map(n => n.id === notificationId ? { ...n, isRead: true } : n)
    );
    setUnreadCount(prev => Math.max(0, prev - 1));
  };

  const markAllAsRead = async () => {
    await api.post('/api/notifications/read-all');
    setNotifications(prev => prev.map(n => ({ ...n, isRead: true })));
    setUnreadCount(0);
  };

  return (
    <>
      <IconButton onClick={(e) => setAnchorEl(e.currentTarget)}>
        <Badge badgeContent={unreadCount} color="error">
          <BellIcon />
        </Badge>
      </IconButton>

      <Popover
        open={Boolean(anchorEl)}
        anchorEl={anchorEl}
        onClose={() => setAnchorEl(null)}
        anchorOrigin={{ vertical: 'bottom', horizontal: 'right' }}
        transformOrigin={{ vertical: 'top', horizontal: 'right' }}
        PaperProps={{ sx: { width: 400, maxHeight: 600 } }}
      >
        <Box sx={{ p: 2, borderBottom: 1, borderColor: 'divider' }}>
          <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
            <Typography variant="h6">Notifications</Typography>
            {unreadCount > 0 && (
              <Button size="small" onClick={markAllAsRead}>
                Mark all as read
              </Button>
            )}
          </Box>
        </Box>

        <List sx={{ maxHeight: 500, overflow: 'auto' }}>
          {notifications.length === 0 ? (
            <ListItem>
              <Typography color="text.secondary">No notifications</Typography>
            </ListItem>
          ) : (
            notifications.map(notification => (
              <NotificationItem
                key={notification.id}
                notification={notification}
                onRead={markAsRead}
              />
            ))
          )}
        </List>
      </Popover>
    </>
  );
}
```

### 3.8 Multi-Tenant Considerations

**Isolation**:
- Notifications are scoped to ecosystems
- Users only see notifications for ecosystems they belong to
- Superadmins see all notifications (with ecosystem filter)

**Delivery**:
- WebSocket rooms per ecosystem
- Email "from" address per ecosystem (custom domains)
- Notification preferences per ecosystem

**Analytics**:
- Track delivery/open/click rates per ecosystem
- Aggregate metrics for superadmins

### 3.9 Testing Requirements

- [ ] Unit tests for notification creation
- [ ] Unit tests for preference filtering
- [ ] Integration tests for delivery channels
- [ ] WebSocket tests for real-time delivery
- [ ] Email delivery tests
- [ ] Load tests (10,000 notifications/second)
- [ ] Multi-tenant isolation tests
- [ ] E2E tests for notification center UI

### 3.10 Documentation

- User guide: "Managing Notifications"
- Developer guide: "Notification System Architecture"
- API documentation: Notification endpoints
- Integration guide: "Adding New Notification Types"

### 3.11 Rollout Plan

1. **Phase 1**: Basic in-app notifications (task completions only)
2. **Phase 2**: Email notifications
3. **Phase 3**: Notification preferences
4. **Phase 4**: All notification types
5. **Phase 5**: Digest mode and batching
6. **Phase 6**: Push notifications (mobile app)

---

## Task 4: Breadcrumbs Navigation

**Priority**: LOW  
**Complexity**: MEDIUM  
**Estimated Effort**: 2-3 days  
**Dependencies**: Routing system, multi-tenant context, role-based access

### 4.1 Overview

A breadcrumb navigation component that shows the current location in the application hierarchy, respecting multi-tenant structure and providing quick navigation to parent pages.

### 4.2 Scope

#### Frontend Components

- **Breadcrumbs Component**
  - Automatic generation from route
  - Manual override for complex routes
  - Ecosystem context awareness
  - Role-based visibility
  - Responsive (collapse on mobile)
  - Keyboard navigation
  - Dropdown for long paths

#### Route Hierarchy

```
/ (Root)
├── /discover (Public)
│   ├── /discover/ecosystem/:slug
│   └── /discover/agent/:slug
├── /ecosystem/:slug (Ecosystem Root)
│   ├── /dashboard
│   ├── /agents
│   │   ├── /agents/new
│   │   └── /agent/:slug
│   │       └── /agent/:slug/edit
│   ├── /chat
│   ├── /conversations
│   │   └── /conversation/:id
│   │       ├── (chat)
│   │       └── /view
│   ├── /content
│   ├── /vector-db
│   ├── /workflows
│   │   ├── /workflows/new
│   │   └── /workflows/:id
│   ├── /tasks
│   │   └── /tasks/:id
│   ├── /settings
│   ├── /analytics
│   ├── /logging
│   ├── /memory
│   ├── /monitoring
│   └── /admin
│       ├── /admin/users
│       └── /admin/invites
└── /superadmin
    ├── /superadmin/ecosystems
    └── /superadmin/users
```

#### Breadcrumb Examples

```
Home > Discover > Ecosystems > Acme Corp

Acme Corp > Dashboard

Acme Corp > Agents > Customer Support Agent

Acme Corp > Agents > Customer Support Agent > Edit

Acme Corp > Conversations > Conversation #123

Acme Corp > Workflows > New Workflow

Acme Corp > Settings > Models

Acme Corp > Admin > Users

Superadmin > All Ecosystems
```

### 4.3 Implementation

```typescript
// components/Breadcrumbs.tsx

import { Breadcrumbs as MuiBreadcrumbs, Link, Typography, Chip } from '@mui/material';
import { NavigateNext, Home } from '@mui/icons-material';
import { useLocation, useNavigate, useParams } from 'react-router-dom';
import { useEcosystem } from '../contexts/EcosystemProvider';

interface BreadcrumbItem {
  label: string;
  path?: string;
  icon?: React.ReactNode;
  chip?: string;
}

export function Breadcrumbs() {
  const location = useLocation();
  const navigate = useNavigate();
  const params = useParams();
  const { name: ecosystemName, slug: ecosystemSlug } = useEcosystem();

  const breadcrumbs = generateBreadcrumbs(location.pathname, params, ecosystemName, ecosystemSlug);

  return (
    <MuiBreadcrumbs
      separator={<NavigateNext fontSize="small" />}
      sx={{ mb: 2 }}
    >
      {breadcrumbs.map((item, index) => {
        const isLast = index === breadcrumbs.length - 1;

        if (isLast) {
          return (
            <Typography key={index} color="text.primary" sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
              {item.icon}
              {item.label}
              {item.chip && <Chip label={item.chip} size="small" sx={{ ml: 1 }} />}
            </Typography>
          );
        }

        return (
          <Link
            key={index}
            underline="hover"
            color="inherit"
            onClick={() => item.path && navigate(item.path)}
            sx={{ display: 'flex', alignItems: 'center', gap: 0.5, cursor: 'pointer' }}
          >
            {item.icon}
            {item.label}
          </Link>
        );
      })}
    </MuiBreadcrumbs>
  );
}

function generateBreadcrumbs(
  pathname: string,
  params: any,
  ecosystemName: string,
  ecosystemSlug: string
): BreadcrumbItem[] {
  const segments = pathname.split('/').filter(Boolean);
  const breadcrumbs: BreadcrumbItem[] = [];

  // Home
  if (segments.length === 0 || segments[0] === 'discover') {
    breadcrumbs.push({ label: 'Home', path: '/', icon: <Home fontSize="small" /> });
  }

  // Discover
  if (segments[0] === 'discover') {
    breadcrumbs.push({ label: 'Discover', path: '/discover' });
    
    if (segments[1] === 'ecosystem' && params.slug) {
      breadcrumbs.push({ label: params.slug, path: `/discover/ecosystem/${params.slug}` });
    } else if (segments[1] === 'agent' && params.slug) {
      breadcrumbs.push({ label: params.slug, path: `/discover/agent/${params.slug}` });
    }
    
    return breadcrumbs;
  }

  // Ecosystem pages
  if (segments[0] === 'ecosystem' && segments[1]) {
    breadcrumbs.push({
      label: ecosystemName,
      path: `/ecosystem/${ecosystemSlug}/dashboard`
    });

    // Map route segments to readable labels
    const routeMap: Record<string, string> = {
      'dashboard': 'Dashboard',
      'agents': 'Agents',
      'chat': 'Chat',
      'conversations': 'Chat History',
      'content': 'Content',
      'vector-db': 'Vector Database',
      'workflows': 'Workflows',
      'tasks': 'Tasks',
      'settings': 'Settings',
      'analytics': 'Analytics',
      'logging': 'Logs',
      'memory': 'Memory',
      'monitoring': 'System Monitoring',
      'admin': 'Admin',
      'users': 'Users',
      'invites': 'Invites',
      'agential-workflows': 'Agential Workflows',
    };

    for (let i = 2; i < segments.length; i++) {
      const segment = segments[i];
      
      // Handle dynamic segments
      if (segment === 'agent' && params.agentSlug) {
        breadcrumbs.push({
          label: params.agentSlug,
          path: `/ecosystem/${ecosystemSlug}/agent/${params.agentSlug}`
        });
      } else if (segment === 'conversation' && params.conversationId) {
        breadcrumbs.push({
          label: `Conversation #${params.conversationId}`,
          path: `/ecosystem/${ecosystemSlug}/conversation/${params.conversationId}`
        });
      } else if (segment === 'edit') {
        breadcrumbs.push({ label: 'Edit' });
      } else if (segment === 'new') {
        breadcrumbs.push({ label: 'New' });
      } else if (segment === 'view') {
        breadcrumbs.push({ label: 'View' });
      } else if (routeMap[segment]) {
        const path = `/ecosystem/${ecosystemSlug}/${segments.slice(2, i + 1).join('/')}`;
        breadcrumbs.push({ label: routeMap[segment], path });
      } else if (params[segment]) {
        // Dynamic ID segments
        breadcrumbs.push({ label: `#${params[segment]}` });
      }
    }
  }

  // Superadmin pages
  if (segments[0] === 'superadmin') {
    breadcrumbs.push({ label: 'Superadmin', chip: 'Admin' });
    
    if (segments[1] === 'ecosystems') {
      breadcrumbs.push({ label: 'All Ecosystems', path: '/superadmin/ecosystems' });
    } else if (segments[1] === 'users') {
      breadcrumbs.push({ label: 'All Users', path: '/superadmin/users' });
    }
  }

  return breadcrumbs;
}
```

### 4.4 Responsive Behavior

**Desktop** (> 900px):
- Show all breadcrumbs
- Truncate long labels with ellipsis
- Tooltip on hover for full label

**Mobile** (< 900px):
- Show only last 2 breadcrumbs
- Dropdown menu for full path
- Back button as first item

### 4.5 Accessibility

- Semantic HTML (`<nav>`, `<ol>`, `<li>`)
- ARIA labels (`aria-label="Breadcrumb navigation"`)
- Keyboard navigation (Tab, Enter)
- Screen reader support

### 4.6 Testing Requirements

- [ ] Unit tests for breadcrumb generation
- [ ] Visual regression tests
- [ ] Accessibility tests
- [ ] Responsive tests (mobile, tablet, desktop)
- [ ] E2E tests for navigation

### 4.7 Documentation

- User guide: "Understanding Breadcrumbs"
- Developer guide: "Customizing Breadcrumbs"

### 4.8 Rollout Plan

1. **Phase 1**: Basic breadcrumbs (static routes)
2. **Phase 2**: Dynamic breadcrumbs (with params)
3. **Phase 3**: Responsive behavior
4. **Phase 4**: Custom overrides for complex routes

---

## Implementation Priority

Based on impact, complexity, and dependencies:

1. **User Profile Page** (HIGH priority, MEDIUM-HIGH complexity)
   - Essential for user management
   - Ties to many systems
   - 3-5 days effort

2. **Global Search** (HIGH priority, VERY HIGH complexity)
   - High user value
   - Complex multi-tenant filtering
   - 1-2 weeks effort

3. **Notifications** (MEDIUM priority, VERY HIGH complexity)
   - Important for engagement
   - Can use Novu to reduce effort
   - 2-3 weeks effort (or 1 week with Novu)

4. **Breadcrumbs** (LOW priority, MEDIUM complexity)
   - Nice-to-have UX improvement
   - 2-3 days effort

---

## Total Effort Estimate

- **User Profile**: 3-5 days
- **Global Search**: 1-2 weeks
- **Notifications**: 2-3 weeks (or 1 week with Novu)
- **Breadcrumbs**: 2-3 days

**Total**: 5-7 weeks (or 3-4 weeks with Novu for notifications)

**Recommended Approach**: Implement in phases, starting with User Profile, then Global Search, then Notifications (using Novu), then Breadcrumbs.

---

## Success Metrics

### User Profile
- 90%+ users complete profile
- < 2 seconds page load time
- 0 security incidents

### Global Search
- < 500ms average search time
- 80%+ search success rate (user finds what they're looking for)
- 50%+ users use search weekly

### Notifications
- 99.9% delivery rate
- < 1 second in-app delivery latency
- 30%+ notification open rate
- < 5% unsubscribe rate

### Breadcrumbs
- 20%+ users click breadcrumbs
- Reduced "back button" usage
- Improved navigation efficiency

---

## Risk Mitigation

### User Profile
- **Risk**: API key leakage
- **Mitigation**: Hash keys, show only prefix, audit logging

### Global Search
- **Risk**: Privacy leaks across ecosystems
- **Mitigation**: Comprehensive access control tests, privacy audits

### Notifications
- **Risk**: Notification spam
- **Mitigation**: Rate limiting, smart batching, easy unsubscribe

### Breadcrumbs
- **Risk**: Incorrect paths for complex routes
- **Mitigation**: Comprehensive route mapping, manual overrides

---

**Next Steps**: Prioritize and schedule these tasks based on product roadmap and resource availability.

