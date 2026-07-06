import { createPublicConversation, createTenantConversation } from '../api'
/**
 * Chat Session Service
 * 
 * Manages chat sessions with lazy conversation creation.
 * Extracted from ConversationHandler for standalone use in chat bubbles.
 */



export type SessionStatus = 'pending' | 'connecting' | 'active' | 'ended' | 'error';

/**
 * Context about where/how a conversation was initiated.
 * This helps agents understand the user's situation and intent.
 */
export interface ConversationContext {
  /** Where the conversation started (chat_page, chat_bubble, landing_page, etc.) */
  source?: string;
  /** URL where conversation was initiated */
  source_url?: string;
  /** UI component that initiated the conversation */
  source_component?: string;
  /** Human-readable description of the source */
  source_description?: string;
  /** What triggered the conversation (user_initiated, task_triggered, etc.) */
  origin?: string;
  /** Related task ID if task-originated */
  task_id?: number;
  /** Related workflow ID if workflow-triggered */
  workflow_id?: number;
  /** Additional metadata */
  extra?: Record<string, any>;
}

export interface ChatMessage {
  id?: number;
  role: 'user' | 'assistant' | 'system';
  content: string;
  timestamp: Date;
  metadata?: Record<string, any>;
}

export interface ChatSession {
  id: string;  // Local session ID (UUID)
  conversationId: number | null;  // DB ID, null until created
  agentId: number;
  ecosystemId: number;
  agentName: string;
  status: SessionStatus;
  messages: ChatMessage[];
  error?: string;
  createdAt: Date;
  context?: ConversationContext;  // Where/how conversation started
}

export interface ChatSessionEvents {
  onStatusChange?: (status: SessionStatus) => void;
  onConversationCreated?: (conversationId: number) => void;
  onMessage?: (message: ChatMessage) => void;
  onError?: (error: string) => void;
}

/**
 * Generate a unique session ID
 */
function generateSessionId(): string {
  return `session_${Date.now()}_${Math.random().toString(36).substr(2, 9)}`;
}

/**
 * ChatSessionService - Manages a single chat session lifecycle
 */
export class ChatSessionService {
  private session: ChatSession;
  private events: ChatSessionEvents;
  private isPublicAgent: boolean;
  private context?: ConversationContext;
  private idempotencyKey?: string;

  constructor(
    agentId: number,
    ecosystemId: number,
    agentName: string,
    events: ChatSessionEvents = {},
    isPublicAgent: boolean = false,
    context?: ConversationContext,
    idempotencyKey?: string
  ) {
    this.session = {
      id: generateSessionId(),
      conversationId: null,
      agentId,
      ecosystemId,
      agentName,
      status: 'pending',
      messages: [],
      createdAt: new Date(),
      context
    };
    this.events = events;
    this.isPublicAgent = isPublicAgent;
    this.context = context;
    this.idempotencyKey = idempotencyKey;
  }

  /**
   * Get current session state
   */
  getSession(): ChatSession {
    return { ...this.session };
  }

  /**
   * Get conversation ID (null if not yet created)
   */
  getConversationId(): number | null {
    return this.session.conversationId;
  }

  /**
   * Check if session has an active conversation
   */
  hasConversation(): boolean {
    return this.session.conversationId !== null;
  }

  /**
   * Get session status
   */
  getStatus(): SessionStatus {
    return this.session.status;
  }

  /**
   * Update session status
   */
  private setStatus(status: SessionStatus): void {
    this.session.status = status;
    this.events.onStatusChange?.(status);
  }

  /**
   * Create a conversation on the backend (lazy - called on first interaction)
   */
  async createConversation(): Promise<number> {
    if (this.session.conversationId) {
      return this.session.conversationId;
    }

    this.setStatus('connecting');

    try {
      let responseData: { conversation_id?: number; id?: number };
      
      if (this.isPublicAgent) {
        // Use public endpoint for public agents (context is passed in body)
        const body: Record<string, any> = {};
        if (this.context) {
          body.source = this.context.source;
          body.source_url = this.context.source_url;
          body.source_component = this.context.source_component;
          // Optional enrichment (supported by public chat initiation)
          if (this.context.source_description) body.source_description = this.context.source_description;
          if (this.context.origin) body.origin = this.context.origin;
          if (this.context.extra) body.extra = this.context.extra;

          // Optional: public guest visibility hint (landing-page voice should be publicly joinable).
          // The backend expects `guest_visibility` at the top-level body.
          const rawVis =
            (this.context as any)?.guest_visibility ??
            (this.context.extra as any)?.guest_visibility ??
            (this.context.extra as any)?.guestVisibility ??
            null;
          const vis = typeof rawVis === 'string' ? rawVis.trim().toLowerCase() : null;
          if (vis === 'public' || vis === 'private') {
            body.guest_visibility = vis;
          }
        }
        const response = await createPublicConversation(this.session.agentId, body);
        responseData = response.data;
      } else {
        // Use standard authenticated endpoint with full context support
        const payload: Record<string, any> = {
          agent_id: this.session.agentId,
          title: `Chat with ${this.session.agentName}`
        };

        // Optional idempotency key (dedupes accidental double-creates server-side).
        if (this.idempotencyKey) {
          payload.idempotency_key = this.idempotencyKey;
        }
        
        // Include conversation context if provided
        if (this.context) {
          payload.context = {
            source: this.context.source,
            source_url: this.context.source_url,
            source_component: this.context.source_component,
            source_description: this.context.source_description,
            origin: this.context.origin || 'user_initiated',
            modality: 'text',
            surface: this.context.source_component || this.context.source || 'chat_session_service',
            audience: 'authenticated',
            transport: 'http+sse',
            task_id: this.context.task_id,
            workflow_id: this.context.workflow_id,
            extra: this.context.extra
          };
        }
        
        const response = await createTenantConversation(payload, {
          headers: {
            'X-Ecosystem-ID': this.session.ecosystemId.toString()
          }
        });
        responseData = response.data;
      }

      // Handle different response structures
      const conversationId = responseData.conversation_id || responseData.id;
      this.session.conversationId = conversationId;
      this.setStatus('active');
      this.events.onConversationCreated?.(conversationId);
      
      return conversationId;
    } catch (error: any) {
      const errorMessage = error.response?.data?.detail || error.message || 'Failed to create conversation';
      this.session.error = errorMessage;
      this.setStatus('error');
      this.events.onError?.(errorMessage);
      throw error;
    }
  }

  /**
   * Ensure conversation exists, creating if necessary
   */
  async ensureConversation(): Promise<number> {
    if (this.session.conversationId) {
      return this.session.conversationId;
    }
    return this.createConversation();
  }

  /**
   * Add a message to the local session
   */
  addMessage(message: ChatMessage): void {
    this.session.messages.push(message);
    this.events.onMessage?.(message);
  }

  /**
   * End the session
   */
  endSession(): void {
    this.setStatus('ended');
  }

  /**
   * Get WebSocket URL for voice chat
   */
  getVoiceWebSocketUrl(): string | null {
    if (!this.session.conversationId) {
      return null;
    }
    
    const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
    const hostname = window.location.hostname;
    const port = window.location.port;
    const baseUrl = `${protocol}//${hostname}${port ? `:${port}` : ''}`;
    
    // Build query params
    const params = new URLSearchParams();
    params.set('ecosystem', this.session.ecosystemId.toString());
    
    // Add public flag for public agents (allows WebSocket without auth token)
    if (this.isPublicAgent) {
      params.set('public', 'true');
    }

    // SEC-008: Auth is now handled via httpOnly cookies.
    // WebSocket connections send cookies during the HTTP upgrade handshake.
    // No need to pass token via query param - cookies are included automatically.
    
    return `${baseUrl}/api/voice/ws/${this.session.conversationId}?${params.toString()}`;
  }
}

/**
 * Factory function to create a chat session
 */
export function createChatSession(
  agentId: number,
  ecosystemId: number,
  agentName: string,
  events?: ChatSessionEvents,
  isPublicAgent?: boolean,
  context?: ConversationContext,
  idempotencyKey?: string
): ChatSessionService {
  return new ChatSessionService(agentId, ecosystemId, agentName, events, isPublicAgent, context, idempotencyKey);
}

/**
 * Helper to build context from current page
 */
export function buildContextFromLocation(
  source: string,
  component?: string
): ConversationContext {
  return {
    source,
    source_url: window.location.pathname,
    source_component: component,
    origin: 'user_initiated'
  };
}

