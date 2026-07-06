# LaborForge v2.0: Unified Participant Architecture

## Executive Summary

LaborForge v2.0 introduces a **unified participant model** where users and agents are first-class, peer participants in the ecosystem. Both can initiate actions, own resources, collaborate, and operate autonomously. This architectural shift enables true autonomous AI ecosystems while maintaining clear provenance, permissions, and accountability.

## Core Philosophy

### Current (v1.x): User-Centric
- **Users own everything**: Conversations, documents, workflows
- **Agents are tools**: Invoked by users, can't act independently
- **User ID required**: Most operations need a user context
- **Permission model**: User-based access control

### Target (v2.0): Participant-Centric
- **Participants create and own**: Both users and agents are creators
- **Autonomous actors**: Agents can initiate, decide, and execute independently
- **Flexible attribution**: Operations tracked to actual initiator (user/agent/system)
- **Permission model**: Capability-based, role-based, context-aware

## Guiding Principles

1. **Peer Status**: Users and agents are peers with distinct capabilities
2. **Clear Provenance**: Always know who/what initiated an action and why
3. **Autonomous Agency**: Agents can operate without user intervention
4. **Collaborative by Default**: Easy for users and agents to work together
5. **Backward Compatible**: Gradual migration path from v1.x
6. **Secure by Design**: Clear boundaries and permission models

---

## Part 1: Data Model Changes

### 1.1 Unified Participant Base

#### New Abstract Base
```python
class Participant(Base):
    """
    Abstract base for any entity that can participate in ecosystem activities.
    Users and Agents both inherit from this.
    """
    __abstract__ = True
    
    # Core identity
    id = Column(Integer, primary_key=True)
    participant_type = Column(String, nullable=False)  # "user" or "agent"
    
    # Universal attributes
    display_name = Column(String, nullable=False)
    bio = Column(Text, nullable=True)
    avatar_url = Column(String, nullable=True)
    status = Column(String, default="active")  # active, inactive, suspended
    
    # Capabilities
    capabilities = Column(JSON, default=[], nullable=False)
    # e.g., ["create_conversations", "use_tools", "access_documents", "create_agents"]
    
    # Reputation & Trust
    reputation_score = Column(Float, default=0.0)
    trust_level = Column(String, default="untrusted")  # untrusted, basic, trusted, verified
    
    # Activity tracking
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now())
    last_active_at = Column(TIMESTAMP(timezone=True))
    activity_count = Column(Integer, default=0)
```

#### Enhanced User Model
```python
class User(Participant):
    """Human user of the platform - inherits from Participant"""
    __tablename__ = "users"
    
    # Human-specific fields
    email = Column(String, unique=True, nullable=False, index=True)
    username = Column(String, unique=True, nullable=False, index=True)
    hashed_password = Column(String, nullable=True)
    is_superuser = Column(Boolean, default=False)
    
    # User-specific capabilities
    can_create_agents = Column(Boolean, default=True)
    can_manage_ecosystem = Column(Boolean, default=False)
    
    # Relationships (participant-level)
    ecosystem_memberships = relationship("ParticipantEcosystemMembership")
    conversations = relationship("ConversationParticipant", foreign_keys="[ConversationParticipant.participant_id]")
    owned_resources = relationship("Resource", foreign_keys="[Resource.owner_id]")
```

#### Enhanced Agent Model
```python
class Agent(Participant):
    """AI agent in the platform - inherits from Participant"""
    __tablename__ = "agents"
    
    # Agent-specific fields
    slug = Column(String, unique=True, nullable=False, index=True)
    persona = Column(Text, nullable=True)
    instructions = Column(Text, nullable=True)
    provider = Column(String, nullable=False)
    model = Column(String, nullable=False)
    
    # Agent-specific capabilities
    is_platform_agent = Column(Boolean, default=False)
    can_create_conversations = Column(Boolean, default=True)
    can_use_tools = Column(Boolean, default=True)
    can_access_memory = Column(Boolean, default=True)
    
    # Autonomy settings
    autonomy_level = Column(String, default="supervised")
    # "supervised" - needs approval for actions
    # "semi-autonomous" - can act within bounds
    # "autonomous" - full independence
    
    # Learning & Memory
    memory_enabled = Column(Boolean, default=True)
    learning_enabled = Column(Boolean, default=True)
    
    # Relationships (participant-level)
    ecosystem_memberships = relationship("ParticipantEcosystemMembership")
    conversations = relationship("ConversationParticipant", foreign_keys="[ConversationParticipant.participant_id]")
    owned_resources = relationship("Resource", foreign_keys="[Resource.owner_id]")
```

### 1.2 Unified Ecosystem Membership

```python
class ParticipantEcosystemMembership(Base):
    """
    Replaces both UserEcosystemMembership and (implicit) agent ecosystem relations.
    Both users and agents have memberships in ecosystems.
    """
    __tablename__ = "participant_ecosystem_memberships"
    
    id = Column(Integer, primary_key=True)
    participant_id = Column(Integer, nullable=False, index=True)
    participant_type = Column(String, nullable=False)  # "user" or "agent"
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id"), nullable=False)
    
    # Role in this ecosystem
    role = Column(String, default="member")
    # Users: "admin", "member", "guest"
    # Agents: "system_agent", "user_agent", "assistant"
    
    # Permissions specific to this ecosystem
    permissions = Column(JSON, default=[], nullable=False)
    
    # Status
    status = Column(String, default="active")
    joined_at = Column(TIMESTAMP(timezone=True), server_default=func.now())
    last_active_at = Column(TIMESTAMP(timezone=True))
```

### 1.3 Unified Conversation Model

```python
class Conversation(Base):
    """
    Conversations are now participant-centric.
    Any participant can initiate, any can participate.
    """
    __tablename__ = "conversations"
    
    id = Column(Integer, primary_key=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id"), nullable=False)
    
    # Polymorphic creator
    created_by_id = Column(Integer, nullable=True)
    created_by_type = Column(String, nullable=True)  # "user", "agent", "system", "scheduled_task"
    
    # For scheduled tasks or system-initiated
    initiated_by_source = Column(String, nullable=True)  # "scheduled_task", "webhook", "api", "manual"
    initiated_by_source_id = Column(String, nullable=True)  # task_id, webhook_id, etc.
    
    # Conversation metadata
    title = Column(String, nullable=True)
    conversation_type = Column(String, default="multi-participant")
    # "user-agent", "agent-agent", "user-user", "multi-agent", "autonomous-agent", "mixed"
    
    status = Column(String, default="active")
    
    # Orchestration (for multi-agent)
    orchestration_mode = Column(String, nullable=True)
    supervisor_id = Column(Integer, nullable=True)
    supervisor_type = Column(String, nullable=True)
    
    # LangGraph integration
    langgraph_thread_id = Column(String, unique=True, nullable=False, index=True)
    
    # Provenance chain
    provenance = Column(JSON, default={}, nullable=True)
    # {
    #   "initiated_by": {"id": 5, "type": "agent", "name": "Admin Agent"},
    #   "triggered_by": {"type": "scheduled_task", "task_id": "abc123"},
    #   "context": {"workflow_id": 42, "step": 3},
    #   "parent_conversation_id": 100
    # }
    
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now())
    updated_at = Column(TIMESTAMP(timezone=True), onupdate=func.now())
    
    # Relationships
    participants = relationship("ConversationParticipant", back_populates="conversation")
    messages = relationship("Message", back_populates="conversation")
```

### 1.4 Unified Conversation Participants

```python
class ConversationParticipant(Base):
    """
    Junction table for conversation participants.
    Both users and agents are participants.
    """
    __tablename__ = "conversation_participants"
    
    id = Column(Integer, primary_key=True)
    conversation_id = Column(Integer, ForeignKey("conversations.id"), nullable=False)
    
    # Polymorphic participant
    participant_id = Column(Integer, nullable=False, index=True)
    participant_type = Column(String, nullable=False)  # "user" or "agent"
    
    # Role in this conversation
    role = Column(String, default="participant")
    # "initiator", "participant", "observer", "supervisor", "moderator"
    
    # Participation metadata
    joined_at = Column(TIMESTAMP(timezone=True), server_default=func.now())
    last_active_at = Column(TIMESTAMP(timezone=True))
    message_count = Column(Integer, default=0)
    
    # Permissions in this conversation
    can_send_messages = Column(Boolean, default=True)
    can_read_messages = Column(Boolean, default=True)
    can_invite_others = Column(Boolean, default=False)
    can_modify_settings = Column(Boolean, default=False)
    
    # Status
    status = Column(String, default="active")  # active, inactive, removed
    
    # Relationships
    conversation = relationship("Conversation", back_populates="participants")
```

### 1.5 Unified Message Model

```python
class Message(Base):
    """
    Messages can be sent by any participant.
    """
    __tablename__ = "messages"
    
    id = Column(Integer, primary_key=True)
    conversation_id = Column(Integer, ForeignKey("conversations.id"), nullable=False)
    
    # Polymorphic sender
    sender_id = Column(Integer, nullable=False, index=True)
    sender_type = Column(String, nullable=False)  # "user" or "agent"
    
    # Message content
    content = Column(Text, nullable=False)
    role = Column(String, nullable=False)  # "user", "assistant", "system", "function"
    
    # Metadata
    model_used = Column(String, nullable=True)  # If sent by agent
    provider_used = Column(String, nullable=True)  # If sent by agent
    tokens_used = Column(Integer, default=0)
    
    # Tool usage
    tool_usage_details = Column(JSON, nullable=True)
    
    # Provenance
    in_reply_to_id = Column(Integer, ForeignKey("messages.id"), nullable=True)
    message_metadata = Column(JSON, default={}, nullable=True)
    
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now())
    
    # Relationships
    conversation = relationship("Conversation", back_populates="messages")
```

### 1.6 Unified Resource Ownership

```python
class Resource(Base):
    """
    Generic resource that can be owned by any participant.
    Documents, workflows, tools, memories, etc.
    """
    __tablename__ = "resources"
    
    id = Column(Integer, primary_key=True)
    resource_type = Column(String, nullable=False)  # "document", "workflow", "tool", "dataset"
    resource_id = Column(String, nullable=False)  # ID within that resource type
    
    # Polymorphic owner
    owner_id = Column(Integer, nullable=True, index=True)
    owner_type = Column(String, nullable=True)  # "user", "agent", "system"
    
    # Polymorphic creator (who made it)
    created_by_id = Column(Integer, nullable=True)
    created_by_type = Column(String, nullable=True)
    
    # Ecosystem context
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id"), nullable=False)
    
    # Access control
    visibility = Column(String, default="private")  # "private", "ecosystem", "public"
    access_rules = Column(JSON, default={}, nullable=True)
    
    # Metadata
    name = Column(String, nullable=True)
    description = Column(Text, nullable=True)
    tags = Column(JSON, default=[], nullable=True)
    
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now())
    updated_at = Column(TIMESTAMP(timezone=True), onupdate=func.now())
```

### 1.7 Unified Activity Log

```python
class Activity(Base):
    """
    Unified activity log for all participant actions.
    """
    __tablename__ = "activities"
    
    id = Column(Integer, primary_key=True)
    
    # Actor (who did it)
    actor_id = Column(Integer, nullable=False, index=True)
    actor_type = Column(String, nullable=False)  # "user", "agent", "system"
    
    # Action
    action_type = Column(String, nullable=False)
    # "create_conversation", "send_message", "use_tool", 
    # "create_agent", "upload_document", "start_workflow"
    
    # Target (what was acted upon)
    target_id = Column(Integer, nullable=True)
    target_type = Column(String, nullable=True)  # "conversation", "document", "agent"
    
    # Context
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id"), nullable=False)
    conversation_id = Column(Integer, nullable=True)
    
    # Details
    action_details = Column(JSON, default={}, nullable=True)
    result_status = Column(String, nullable=True)  # "success", "failure", "pending"
    
    # Provenance
    triggered_by = Column(JSON, nullable=True)
    # {"type": "user_request", "source": "ui"}
    # {"type": "scheduled_task", "task_id": "abc"}
    # {"type": "agent_decision", "reasoning": "..."}
    
    timestamp = Column(TIMESTAMP(timezone=True), server_default=func.now(), index=True)
```

---

## Part 2: Permission & Authorization Model

### 2.1 Capability-Based Permissions

```python
class Capability(Base):
    """
    Capabilities that can be granted to participants.
    """
    __tablename__ = "capabilities"
    
    id = Column(Integer, primary_key=True)
    name = Column(String, unique=True, nullable=False)
    display_name = Column(String, nullable=False)
    description = Column(Text, nullable=True)
    category = Column(String, nullable=False)  # "conversation", "resource", "ecosystem", "system"
    
    # Scope
    scope_level = Column(String, nullable=False)  # "system", "ecosystem", "resource"
    
    # Requirements
    requires_capabilities = Column(JSON, default=[], nullable=True)  # Dependencies
    conflicts_with = Column(JSON, default=[], nullable=True)  # Mutually exclusive
    
    # Risk level
    risk_level = Column(String, default="low")  # "low", "medium", "high", "critical"
    requires_approval = Column(Boolean, default=False)


class ParticipantCapability(Base):
    """
    Junction table: which participant has which capabilities.
    """
    __tablename__ = "participant_capabilities"
    
    id = Column(Integer, primary_key=True)
    participant_id = Column(Integer, nullable=False, index=True)
    participant_type = Column(String, nullable=False)
    capability_id = Column(Integer, ForeignKey("capabilities.id"), nullable=False)
    
    # Scope of this capability grant
    scope_type = Column(String, nullable=False)  # "system", "ecosystem", "resource"
    scope_id = Column(Integer, nullable=True)  # ecosystem_id or resource_id if scoped
    
    # Grant details
    granted_by_id = Column(Integer, nullable=True)
    granted_by_type = Column(String, nullable=True)
    granted_at = Column(TIMESTAMP(timezone=True), server_default=func.now())
    expires_at = Column(TIMESTAMP(timezone=True), nullable=True)
    
    # Conditions
    conditions = Column(JSON, default={}, nullable=True)
    # e.g., {"time_range": "business_hours", "rate_limit": 100}
```

### 2.2 Role-Based Access Control (RBAC)

```python
class Role(Base):
    """
    Roles bundle capabilities for easy assignment.
    """
    __tablename__ = "roles"
    
    id = Column(Integer, primary_key=True)
    name = Column(String, unique=True, nullable=False)
    display_name = Column(String, nullable=False)
    description = Column(Text, nullable=True)
    
    # Applies to
    applicable_to = Column(JSON, default=["user", "agent"], nullable=False)
    
    # Bundled capabilities
    capabilities = relationship("RoleCapability", back_populates="role")


class ParticipantRole(Base):
    """
    Assign roles to participants.
    """
    __tablename__ = "participant_roles"
    
    id = Column(Integer, primary_key=True)
    participant_id = Column(Integer, nullable=False, index=True)
    participant_type = Column(String, nullable=False)
    role_id = Column(Integer, ForeignKey("roles.id"), nullable=False)
    
    # Scope
    scope_type = Column(String, nullable=False)  # "system", "ecosystem", "conversation"
    scope_id = Column(Integer, nullable=True)
    
    assigned_by_id = Column(Integer, nullable=True)
    assigned_by_type = Column(String, nullable=True)
    assigned_at = Column(TIMESTAMP(timezone=True), server_default=func.now())
```

### 2.3 Default Capabilities

#### User Default Capabilities
- `view_own_conversations`
- `create_conversations`
- `send_messages`
- `upload_documents`
- `create_agents` (if enabled)
- `use_basic_tools`
- `manage_own_profile`

#### Agent Default Capabilities
- `create_conversations` (if `can_create_conversations=True`)
- `send_messages`
- `use_tools` (if `can_use_tools=True`)
- `access_memory` (if `can_access_memory=True`)
- `read_documents` (scoped to ecosystem)
- `participate_in_conversations`

#### System Agent Additional Capabilities
- `create_scheduled_tasks`
- `monitor_system_health`
- `manage_ecosystem_settings`
- `perform_maintenance`
- `access_all_conversations` (read-only)

---

## Part 3: API Changes

### 3.1 Unified Participant Endpoints

```python
# GET /api/participants
# Get all participants (users + agents) in an ecosystem
def list_participants(ecosystem_id: int, type: Optional[str] = None):
    """
    type: "user", "agent", or None (all)
    """
    pass

# GET /api/participants/{participant_type}/{participant_id}
def get_participant(participant_type: str, participant_id: int):
    """
    Get details for any participant (user or agent)
    """
    pass

# GET /api/participants/{participant_type}/{participant_id}/capabilities
def get_participant_capabilities(participant_type: str, participant_id: int):
    pass

# POST /api/participants/{participant_type}/{participant_id}/capabilities
def grant_capability(participant_type: str, participant_id: int, capability_data: dict):
    pass
```

### 3.2 Conversation Creation (Polymorphic)

```python
# POST /api/conversations
def create_conversation(data: ConversationCreate):
    """
    {
        "ecosystem_id": 1,
        "created_by": {
            "type": "user",  // or "agent" or "system"
            "id": 5
        },
        "initiated_by_source": "scheduled_task",  // optional
        "initiated_by_source_id": "task-abc123",  // optional
        "title": "Discussion about X",
        "conversation_type": "multi-participant",
        "participants": [
            {"type": "user", "id": 5, "role": "initiator"},
            {"type": "agent", "id": 2, "role": "assistant"}
        ],
        "provenance": {
            "triggered_by": {"type": "scheduled_task", "task_id": "abc123"}
        }
    }
    """
    pass
```

### 3.3 Message Sending (Polymorphic)

```python
# POST /api/conversations/{conversation_id}/messages
def send_message(conversation_id: int, message_data: MessageCreate):
    """
    {
        "sender": {
            "type": "user",  // or "agent"
            "id": 5
        },
        "content": "Hello, agent!",
        "role": "user"  // or "assistant"
    }
    """
    pass
```

### 3.4 Resource Ownership

```python
# GET /api/resources
def list_resources(
    ecosystem_id: int,
    owner_type: Optional[str] = None,
    owner_id: Optional[int] = None
):
    """
    Get resources, optionally filtered by owner.
    owner_type: "user", "agent", or None
    """
    pass

# POST /api/resources
def create_resource(resource_data: ResourceCreate):
    """
    {
        "resource_type": "document",
        "owner": {
            "type": "agent",
            "id": 3
        },
        "created_by": {
            "type": "agent",
            "id": 3
        },
        "ecosystem_id": 1,
        "name": "Research Summary",
        "visibility": "ecosystem"
    }
    """
    pass
```

### 3.5 Activity Tracking

```python
@app.middleware("http")
async def track_activity(request: Request, call_next):
    """
    Automatically track all participant actions.
    """
    # Extract actor from request (user or agent)
    actor = extract_actor_from_request(request)
    
    response = await call_next(request)
    
    # Log activity
    if actor and is_trackable_action(request):
        log_activity(
            actor_id=actor["id"],
            actor_type=actor["type"],
            action_type=determine_action_type(request),
            target_id=extract_target_from_request(request),
            target_type=extract_target_type_from_request(request)
        )
    
    return response
```

---

## Part 4: Frontend Changes

### 4.1 Unified Participant UI

#### Participant Selector Component
```typescript
interface Participant {
  id: number;
  type: 'user' | 'agent';
  display_name: string;
  avatar_url?: string;
  status: string;
  capabilities: string[];
}

const ParticipantSelector: React.FC<{
  ecosystem_id: number;
  onSelect: (participant: Participant) => void;
  filter?: {
    types?: ('user' | 'agent')[];
    capabilities?: string[];
  }
}> = ({ ecosystem_id, onSelect, filter }) => {
  // Show users AND agents in unified list
  // Visual differentiation (user icon vs robot icon)
  // Filter by type if needed
};
```

#### Conversation Participants Display
```typescript
const ConversationParticipants: React.FC<{
  conversation_id: number;
}> = ({ conversation_id }) => {
  return (
    <ParticipantList>
      {participants.map(p => (
        <ParticipantChip
          key={`${p.type}-${p.id}`}
          participant={p}
          icon={p.type === 'user' ? <PersonIcon /> : <SmartToyIcon />}
          role={p.role}
        />
      ))}
    </ParticipantList>
  );
};
```

### 4.2 Message Attribution

```typescript
interface Message {
  id: number;
  sender: {
    id: number;
    type: 'user' | 'agent';
    display_name: string;
    avatar_url?: string;
  };
  content: string;
  created_at: string;
}

const MessageBubble: React.FC<{message: Message}> = ({ message }) => {
  const isAgent = message.sender.type === 'agent';
  
  return (
    <Box sx={{ 
      alignSelf: isAgent ? 'flex-start' : 'flex-end',
      bgcolor: isAgent ? 'primary.light' : 'secondary.light'
    }}>
      <Avatar src={message.sender.avatar_url}>
        {isAgent ? <SmartToyIcon /> : <PersonIcon />}
      </Avatar>
      <Typography variant="caption">{message.sender.display_name}</Typography>
      <Typography>{message.content}</Typography>
    </Box>
  );
};
```

### 4.3 Resource Browser

```typescript
const ResourceBrowser: React.FC = () => {
  const [ownerFilter, setOwnerFilter] = useState<{
    type?: 'user' | 'agent';
    id?: number;
  }>({});
  
  return (
    <>
      <FilterBar>
        <OwnerFilter 
          onChange={setOwnerFilter}
          options={[
            { label: "My Resources", type: "user", id: currentUser.id },
            { label: "Agent-Created", type: "agent" },
            { label: "All Resources", type: undefined }
          ]}
        />
      </FilterBar>
      
      <ResourceGrid resources={filteredResources}>
        {resource => (
          <ResourceCard 
            resource={resource}
            owner={resource.owner}
            showOwnerType={true}
          />
        )}
      </ResourceGrid>
    </>
  );
};
```

### 4.4 Agent Autonomy Controls

```typescript
const AgentSettings: React.FC<{agent: Agent}> = ({ agent }) => {
  return (
    <>
      <FormControl>
        <FormLabel>Autonomy Level</FormLabel>
        <RadioGroup value={agent.autonomy_level}>
          <Radio value="supervised" label="Supervised - Requires approval" />
          <Radio value="semi-autonomous" label="Semi-Autonomous - Acts within bounds" />
          <Radio value="autonomous" label="Autonomous - Full independence" />
        </RadioGroup>
      </FormControl>
      
      <FormControl>
        <FormLabel>Capabilities</FormLabel>
        <CapabilityManager 
          participant={agent}
          onCapabilityChange={handleCapabilityChange}
        />
      </FormControl>
    </>
  );
};
```

---

## Part 5: Behavioral Changes

### 5.1 Autonomous Agent Actions

#### Agents Can Now:
1. **Initiate Conversations**
   ```python
   # Agent autonomously starts a conversation
   conversation = create_conversation_as_agent(
       agent_id=admin_agent.id,
       ecosystem_id=1,
       title="Daily Health Check",
       initiated_by_source="scheduled_task"
   )
   ```

2. **Create Resources**
   ```python
   # Agent creates a document from research
   document = create_document(
       owner_type="agent",
       owner_id=research_agent.id,
       created_by_type="agent",
       created_by_id=research_agent.id,
       content=research_summary,
       visibility="ecosystem"
   )
   ```

3. **Invite Participants**
   ```python
   # Agent invites user to conversation
   if agent.has_capability("invite_participants", conversation_id):
       add_participant_to_conversation(
           conversation_id=conv.id,
           participant_type="user",
           participant_id=user.id,
           invited_by_type="agent",
           invited_by_id=agent.id
       )
   ```

4. **Execute Workflows**
   ```python
   # Agent starts a workflow autonomously
   if agent.has_capability("execute_workflows"):
       workflow_execution = start_workflow(
           workflow_id=workflow.id,
           triggered_by_type="agent",
           triggered_by_id=agent.id,
           context={"reason": "Scheduled maintenance"}
       )
   ```

### 5.2 Permission Checks

#### Universal Permission Check Function
```python
def can_participant_perform_action(
    participant_id: int,
    participant_type: str,
    action: str,
    target_id: Optional[int] = None,
    target_type: Optional[str] = None,
    context: Optional[dict] = None
) -> bool:
    """
    Universal permission check for any participant performing any action.
    
    Examples:
    - can_participant_perform_action(5, "user", "send_message", conv_id, "conversation")
    - can_participant_perform_action(3, "agent", "create_conversation")
    - can_participant_perform_action(2, "agent", "upload_document", ecosystem_id, "ecosystem")
    """
    # Check participant status
    if not is_participant_active(participant_id, participant_type):
        return False
    
    # Check capability
    if not has_capability(participant_id, participant_type, action):
        return False
    
    # Check scope
    if target_id and target_type:
        if not has_scope_access(participant_id, participant_type, target_id, target_type):
            return False
    
    # Check conditions (rate limits, time windows, etc.)
    if context:
        if not check_conditions(participant_id, participant_type, action, context):
            return False
    
    return True
```

### 5.3 Activity & Provenance Tracking

#### Every Action Tracked
```python
def track_action(
    actor_id: int,
    actor_type: str,
    action_type: str,
    target_id: Optional[int] = None,
    target_type: Optional[str] = None,
    details: Optional[dict] = None,
    triggered_by: Optional[dict] = None
):
    """
    Track any participant action with full provenance.
    """
    activity = Activity(
        actor_id=actor_id,
        actor_type=actor_type,
        action_type=action_type,
        target_id=target_id,
        target_type=target_type,
        action_details=details or {},
        triggered_by=triggered_by or {},
        ecosystem_id=get_ecosystem_from_context(),
        timestamp=datetime.now(timezone.utc)
    )
    db.add(activity)
    db.commit()
    
    # Also update participant's last_active_at
    update_participant_activity(actor_id, actor_type)
```

---

## Part 6: Migration Strategy

### 6.1 Database Migration (Phased)

#### Phase 1: Add New Tables (Non-Breaking)
```sql
-- Add new tables without modifying existing ones
CREATE TABLE participants (...);
CREATE TABLE participant_capabilities (...);
CREATE TABLE capabilities (...);
CREATE TABLE activities (...);
CREATE TABLE resources (...);

-- Add polymorphic columns to existing tables
ALTER TABLE conversations ADD COLUMN created_by_type VARCHAR;
ALTER TABLE conversations ADD COLUMN initiated_by_source VARCHAR;
ALTER TABLE messages ADD COLUMN sender_type VARCHAR;
```

#### Phase 2: Backfill Data
```python
def migrate_users_to_participants():
    """Backfill User -> Participant data"""
    for user in db.query(User).all():
        # Users already inherit from Participant in v2
        # Just set participant_type
        user.participant_type = "user"
        user.capabilities = get_default_user_capabilities()
    db.commit()

def migrate_agents_to_participants():
    """Backfill Agent -> Participant data"""
    for agent in db.query(Agent).all():
        agent.participant_type = "agent"
        agent.capabilities = get_default_agent_capabilities(agent)
    db.commit()

def migrate_conversations():
    """Backfill polymorphic creator fields"""
    for conv in db.query(Conversation).all():
        if conv.created_by_user_id:
            conv.created_by_id = conv.created_by_user_id
            conv.created_by_type = "user"
        else:
            # Agent-initiated (inferred)
            conv.created_by_id = conv.agent_id
            conv.created_by_type = "agent"
            conv.initiated_by_source = "system"
    db.commit()

def migrate_messages():
    """Backfill message sender_type"""
    for msg in db.query(Message).all():
        if msg.sender == "user":
            msg.sender_type = "user"
            # msg.sender_id already set
        else:
            msg.sender_type = "agent"
            # Infer sender_id from conversation agent
    db.commit()
```

#### Phase 3: Create Conversation Participants
```python
def create_conversation_participants():
    """
    Create ConversationParticipant records for all conversations.
    """
    for conv in db.query(Conversation).all():
        # Add creator as participant
        if conv.created_by_type and conv.created_by_id:
            add_participant_record(
                conversation_id=conv.id,
                participant_id=conv.created_by_id,
                participant_type=conv.created_by_type,
                role="initiator"
            )
        
        # Add agent as participant
        add_participant_record(
            conversation_id=conv.id,
            participant_id=conv.agent_id,
            participant_type="agent",
            role="assistant"
        )
        
        # Add any users from messages
        user_ids = get_unique_user_ids_from_messages(conv.id)
        for user_id in user_ids:
            add_participant_record(
                conversation_id=conv.id,
                participant_id=user_id,
                participant_type="user",
                role="participant"
            )
```

#### Phase 4: Deprecate Old Fields (Optional)
```sql
-- Mark old columns as deprecated but keep for rollback
ALTER TABLE conversations 
  RENAME COLUMN created_by_user_id TO _deprecated_created_by_user_id;
```

### 6.2 API Migration (Versioned)

#### v1 API (Backward Compatible)
```python
# Keep v1 endpoints for backward compatibility
@app.post("/api/v1/conversations")
def create_conversation_v1(data: ConversationCreateV1):
    """
    Old API: assumes user-created
    Internally converts to v2 format
    """
    return create_conversation_v2({
        "created_by": {"type": "user", "id": current_user.id},
        **data.dict()
    })
```

#### v2 API (New Unified Model)
```python
@app.post("/api/v2/conversations")
def create_conversation_v2(data: ConversationCreateV2):
    """
    New API: explicit about creator type
    """
    # Validate creator
    validate_participant(data.created_by.type, data.created_by.id)
    
    # Create conversation with polymorphic creator
    return create_conversation_internal(data)
```

### 6.3 Frontend Migration

#### Feature Flags
```typescript
// Gradual rollout of v2 features
const FEATURES = {
  UNIFIED_PARTICIPANTS: isFeatureEnabled('unified_participants'),
  AGENT_AUTONOMY: isFeatureEnabled('agent_autonomy'),
  POLYMORPHIC_RESOURCES: isFeatureEnabled('polymorphic_resources')
};

// Use v1 or v2 API based on feature flag
const api = FEATURES.UNIFIED_PARTICIPANTS 
  ? new ApiClientV2() 
  : new ApiClientV1();
```

#### Component Adapters
```typescript
// Adapter to work with both v1 and v2 data
const ConversationAdapter = {
  getCreator: (conversation: Conversation) => {
    if (conversation.created_by_type) {
      // v2 format
      return {
        id: conversation.created_by_id,
        type: conversation.created_by_type
      };
    } else {
      // v1 format - infer
      return {
        id: conversation.created_by_user_id || conversation.agent_id,
        type: conversation.created_by_user_id ? 'user' : 'agent'
      };
    }
  }
};
```

---

## Part 7: Implementation Roadmap

### Sprint 1: Foundation (2 weeks)
- [ ] Define `Participant` abstract base model
- [ ] Refactor `User` and `Agent` to inherit from `Participant`
- [ ] Create `Capability` and `ParticipantCapability` models
- [ ] Implement default capabilities for users and agents
- [ ] Create `Activity` tracking model

### Sprint 2: Core Migration (2 weeks)
- [ ] Add polymorphic fields to `Conversation` model
- [ ] Add polymorphic fields to `Message` model
- [ ] Create `ConversationParticipant` model
- [ ] Create `Resource` ownership model
- [ ] Write migration scripts (backfill data)

### Sprint 3: Permission System (2 weeks)
- [ ] Implement `can_participant_perform_action()` function
- [ ] Update all permission checks to use new system
- [ ] Implement capability checking middleware
- [ ] Create role-based permission bundles
- [ ] Add permission UI components

### Sprint 4: API Refactoring (2 weeks)
- [ ] Create v2 API endpoints with polymorphic support
- [ ] Maintain v1 API for backward compatibility
- [ ] Update conversation creation to support agent initiation
- [ ] Update message sending to support agent senders
- [ ] Implement participant management endpoints

### Sprint 5: Frontend Updates (2 weeks)
- [ ] Create unified participant components
- [ ] Update message attribution UI
- [ ] Add agent autonomy controls
- [ ] Create resource ownership UI
- [ ] Implement activity/provenance viewer

### Sprint 6: Agent Autonomy (2 weeks)
- [ ] Enable agents to create conversations
- [ ] Enable agents to create resources
- [ ] Implement autonomous workflow execution
- [ ] Add agent decision logging
- [ ] Create agent autonomy dashboard

### Sprint 7: Testing & Polish (2 weeks)
- [ ] Comprehensive integration testing
- [ ] Performance testing (especially permission checks)
- [ ] UI/UX refinement
- [ ] Documentation updates
- [ ] Migration guide for users

### Sprint 8: Rollout (1 week)
- [ ] Feature flag rollout strategy
- [ ] Gradual migration of existing data
- [ ] Monitor for issues
- [ ] Collect user feedback
- [ ] Final cleanup and optimization

**Total Timeline: ~15 weeks (3.5 months)**

---

## Part 8: Benefits & Use Cases

### 8.1 Autonomous Agent Workflows

#### Scheduled Research Agent
```python
# Agent autonomously researches and documents findings
research_agent.schedule_task(
    task="research_ai_ecosystems",
    schedule="daily 4am UTC",
    actions=[
        "search_web('autonomous AI ecosystems')",
        "synthesize_findings()",
        "create_document(findings)",
        "save_to_agent_memory(key_insights)",
        "notify_users_if_significant()"
    ]
)
```

#### System Monitoring Agent
```python
# Agent monitors system health and creates reports
monitoring_agent.autonomously(
    when="health_score < 0.8",
    do=[
        "analyze_system_health()",
        "create_conversation_with_admin_user()",
        "report_issues_found()",
        "suggest_remediation_actions()",
        "create_maintenance_tasks()"
    ]
)
```

### 8.2 Collaborative Workflows

#### User + Agent Document Creation
```
1. User creates document (owner: user)
2. User invites agent to collaborate
3. Agent edits document (attribution tracked)
4. Agent creates supplementary research (owner: agent)
5. User approves and publishes
```

#### Multi-Agent Research Team
```
1. Research Agent A initiates conversation
2. Invites Research Agent B and Data Agent C
3. Agents collaborate autonomously
4. Create shared team memories
5. Produce final report (co-owned by all agents)
6. Invite human user to review
```

### 8.3 Clear Provenance

Every action has clear attribution:
```json
{
  "action": "create_conversation",
  "actor": {"type": "agent", "id": 5, "name": "Admin Agent"},
  "triggered_by": {
    "type": "scheduled_task",
    "task_id": "daily_health_check",
    "schedule": "0 3 * * *"
  },
  "context": {
    "ecosystem_id": 1,
    "autonomy_level": "autonomous",
    "approval_required": false
  },
  "result": {
    "conversation_id": 42,
    "participants": [
      {"type": "agent", "id": 5, "role": "initiator"}
    ]
  }
}
```

---

## Part 9: Security Considerations

### 9.1 Agent Permission Boundaries

#### Default Constraints
- Agents cannot escalate their own permissions
- Agents cannot create other agents (unless explicitly granted)
- Agents cannot delete users or other agents
- Agents cannot modify system settings (unless system agent)
- Agents cannot access resources outside their ecosystem

#### Autonomy Levels
1. **Supervised**: Every action requires user approval
2. **Semi-Autonomous**: Can act within predefined bounds
3. **Autonomous**: Full independence (system agents only)

### 9.2 Resource Access Control

```python
def can_access_resource(
    participant_id: int,
    participant_type: str,
    resource_id: int
) -> bool:
    resource = get_resource(resource_id)
    
    # Owner always has access
    if resource.owner_id == participant_id and resource.owner_type == participant_type:
        return True
    
    # Check visibility
    if resource.visibility == "public":
        return True
    
    if resource.visibility == "ecosystem":
        return is_in_ecosystem(participant_id, participant_type, resource.ecosystem_id)
    
    # Check explicit access rules
    return check_access_rules(participant_id, participant_type, resource.access_rules)
```

### 9.3 Audit Trail

Every participant action is logged with:
- Actor (who)
- Action (what)
- Target (what was affected)
- Context (why, how triggered)
- Result (success/failure)
- Timestamp (when)

This enables:
- Security audits
- Compliance reporting
- Debugging
- Reputation scoring
- Abuse detection

---

## Part 10: Success Metrics

### 10.1 Technical Metrics

- **Permission Check Performance**: < 10ms for permission checks
- **Migration Success Rate**: 100% data migrated without loss
- **API Compatibility**: v1 API remains fully functional
- **Test Coverage**: > 90% for new permission system

### 10.2 Feature Adoption

- **Agent-Initiated Conversations**: Track % of conversations started by agents
- **Agent-Created Resources**: Track resources owned by agents
- **Autonomous Actions**: Track agent actions without user approval
- **Participant Diversity**: Track user+agent collaboration patterns

### 10.3 User Experience

- **Reduced User Friction**: Users don't need to "babysit" agents
- **Increased Agent Value**: Agents provide proactive value
- **Clear Attribution**: Users understand who did what and why
- **Trust & Control**: Users feel in control of agent autonomy

---

## Conclusion

LaborForge v2.0 transforms the platform from a **user-centric AI assistant tool** into a **true autonomous AI ecosystem** where users and agents are peer participants. This architectural shift enables:

1. **Autonomous agents** that can initiate, create, and collaborate independently
2. **Clear provenance** of all actions with full audit trails
3. **Flexible permissions** based on capabilities and roles
4. **Collaborative workflows** between users and agents
5. **Scalable architecture** that supports complex multi-agent scenarios

The migration path is gradual, backward-compatible, and low-risk. Users can opt into new features via feature flags while the system maintains full v1 API compatibility.

**This is the foundation for a platform where AI agents are not tools, but colleagues.**

