import React, { useEffect, useMemo, useRef, useState } from 'react'
import AddCommentIcon from '@mui/icons-material/AddComment'
import ArrowBackIcon from '@mui/icons-material/ArrowBack'
import CloseIcon from '@mui/icons-material/Close'
import { Box, IconButton, Typography } from '@mui/material'
import { getConversationDetails } from '../../api'
import { useSidebarChat } from '../../contexts/SidebarChatContext'
import { createChatSession } from '../../services/chatSessionService'
import { useEcosystem } from '../EcosystemProvider'
import GameChatContainer from '../game-chat/GameChatContainer'
import type { AgentInfo } from '../game-chat/GameAgentHeader'


/**
 * SidebarTextChat
 *
 * A persistent, compact text chat area that lives inside the main sidebar.
 * It reuses the same ChatWindow engine as /chat, but is launched from the sidebar
 * and is intended for short, SMS-like interactions.
 */
export function SidebarTextChat() {
  const { id: ecosystemId } = useEcosystem();
  const { state, closeChat, openLauncher, closeLauncher, setConversationId } = useSidebarChat();
  const [status, setStatus] = useState<'idle' | 'connecting' | 'active' | 'error'>('idle');
  const [error, setError] = useState<string | null>(null);
  const sessionRef = useRef<ReturnType<typeof createChatSession> | null>(null);
  const validatedRef = useRef<{ conversationId: number; ecosystemId: number } | null>(null);
  const idempotencyKeyRef = useRef<string | null>(null);
  const ensureInFlightRef = useRef<Promise<number> | null>(null);

  const agentId = state.agentId;
  const agentName = state.agentName || 'Agent';
  const conversationId = state.conversationId;
  // Use ?? so 0 (if ever valid) is preserved; `||` would treat 0 as missing.
  const chatEcosystemId = state.chatEcosystemId ?? ecosystemId;
  const agentInfo = useMemo<AgentInfo | null>(() => {
    if (!agentId) return null
    return {
      id: agentId,
      slug: String(agentId),
      name: agentName,
      display_name: agentName,
    }
  }, [agentId, agentName])

  const conversationContext = useMemo(() => {
    return {
      source: 'sidebar_chat',
      source_url: window.location.pathname,
      source_component: 'SidebarTextChat',
      source_description: 'Sidebar text chat',
      origin: 'user_initiated',
      extra: {
        ui: 'sidebar',
      },
    };
  }, []);

  useEffect(() => {
    // Only create/ensure conversation when chat is open and we have a target agent.
    if (!state.isOpen) return;
    if (!chatEcosystemId) return;
    if (!agentId) return;

    // If we already have a conversation, validate it once (resets can wipe DB) and then use it.
    if (conversationId) {
      setStatus('active');
      ensureInFlightRef.current = null;
      if (chatEcosystemId) {
        const prev = validatedRef.current;
        const key = { conversationId, ecosystemId: chatEcosystemId };
        const alreadyValidated = prev && prev.conversationId === key.conversationId && prev.ecosystemId === key.ecosystemId;
        if (!alreadyValidated) {
          validatedRef.current = key;
          getConversationDetails(conversationId, { ecosystemId: chatEcosystemId })
            .then(() => {
              // ok
            })
            .catch((e: any) => {
              const statusCode = e?.response?.status;
              if (statusCode === 404) {
                // Conversation no longer exists or not accessible in this ecosystem context.
                // Clear and let the session creator make a new one.
                validatedRef.current = null;
                setError('Previous sidebar conversation not found. Starting a new chat...');
                setConversationId(null);
                setStatus('idle');
              }
            });
        }
      }
      return;
    }

    let cancelled = false;

    const ensure = async () => {
      try {
        setError(null);
        setStatus('connecting');

        // Idempotency key: prevents duplicate conversation creation from React strict-mode/double effects.
        // Persist per (ecosystem, agent) until a conversationId is set.
        const idemStorageKey = `sidebar_chat_idem_v1_${chatEcosystemId}_${agentId}`;
        if (!idempotencyKeyRef.current) {
          try {
            idempotencyKeyRef.current = sessionStorage.getItem(idemStorageKey) || null;
          } catch {
            idempotencyKeyRef.current = null;
          }
        }
        if (!idempotencyKeyRef.current) {
          idempotencyKeyRef.current = `${Date.now()}_${Math.random().toString(36).slice(2, 10)}`;
          try {
            sessionStorage.setItem(idemStorageKey, idempotencyKeyRef.current);
          } catch {
            // ignore
          }
        }

        const session = createChatSession(
          agentId,
          chatEcosystemId,
          agentName,
          {
            onStatusChange: (s) => {
              if (cancelled) return;
              if (s === 'connecting') setStatus('connecting');
              if (s === 'active') setStatus('active');
              if (s === 'error') setStatus('error');
            },
            onConversationCreated: (id) => {
              if (cancelled) return;
              setConversationId(id);
              // Clear idempotency key once we have a durable conversation.
              try {
                sessionStorage.removeItem(idemStorageKey);
              } catch {
                // ignore
              }
              idempotencyKeyRef.current = null;
            },
            onError: (msg) => {
              if (cancelled) return;
              setError(msg);
              setStatus('error');
            },
          },
          false,
          conversationContext,
          idempotencyKeyRef.current
        );

        sessionRef.current = session;
        const id = await session.ensureConversation();
        if (cancelled) return;
        // Ensure sidebar state has a conversation id (ChatWindow requires it for sending).
        setConversationId(id);
        setStatus('active');
        return id;
      } catch (e: any) {
        if (cancelled) return;
        const msg = e?.response?.data?.detail || e?.message || 'Failed to start sidebar chat';
        setError(msg);
        setStatus('error');
        throw e;
      }
    };

    // Prevent accidental double-creates (React strict-mode / rerenders) by ensuring only one in-flight create/ensure.
    if (!ensureInFlightRef.current) {
      ensureInFlightRef.current = ensure().finally(() => {
        ensureInFlightRef.current = null;
      });
    }

    return () => {
      cancelled = true;
    };
  }, [state.isOpen, chatEcosystemId, agentId, agentName, conversationId, conversationContext, setConversationId]);

  const handleNewChat = () => {
    // Start a fresh conversation with the currently selected agent.
    // We keep agent selection but clear conversationId so ChatSessionService creates a new one.
    sessionRef.current = null;
    ensureInFlightRef.current = null;
    setError(null);
    setStatus('idle');
    setConversationId(null);
  };

  return (
    <Box sx={{ display: 'flex', flexDirection: 'column', height: '100%', minHeight: 0, overflowX: 'hidden' }}>
      {/* Header row */}
      <Box
        sx={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          px: 1.5,
          py: 1,
          borderBottom: 1,
          borderColor: 'divider',
        }}
      >
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, minWidth: 0 }}>
          <IconButton
            size="small"
            onClick={() => {
              closeChat();
              openLauncher();
            }}
            aria-label="Back to menu"
            sx={{ flexShrink: 0 }}
          >
            <ArrowBackIcon fontSize="small" />
          </IconButton>
          <Box sx={{ minWidth: 0 }}>
          <Typography variant="body2" fontWeight={600} noWrap>
            {agentName}
          </Typography>
          <Typography variant="caption" color="text.secondary" noWrap>
            {status === 'connecting' ? 'Connecting...' : status === 'error' ? 'Error' : 'Sidebar chat'}
          </Typography>
          </Box>
        </Box>
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
          <IconButton
            size="small"
            onClick={handleNewChat}
            aria-label="New chat"
            disabled={!agentId || !ecosystemId}
          >
            <AddCommentIcon fontSize="small" />
          </IconButton>
          <IconButton
            size="small"
            onClick={() => {
              closeChat();
              closeLauncher();
            }}
            aria-label="Close sidebar chat"
          >
            <CloseIcon fontSize="small" />
          </IconButton>
        </Box>
      </Box>

      {error && (
        <Box sx={{ px: 1.5, py: 1, borderBottom: 1, borderColor: 'divider', color: 'error.main', fontSize: 12 }}>
          {error}
        </Box>
      )}

      <Box sx={{ flex: 1, minHeight: 0, height: '100%' }}>
        {state.isOpen && agentId && chatEcosystemId == null ? (
          <Box sx={{ px: 1.5, py: 2, color: 'text.secondary', fontSize: 12 }}>
            Ecosystem context is not available, so this chat cannot reach the API. Open a workspace with an
            active ecosystem, or try again after the page finishes loading.
          </Box>
        ) : null}
        {agentId && agentInfo && chatEcosystemId != null ? (
          <GameChatContainer
            key={`sidebar-chat-${agentId}`}
            agentId={agentId}
            agent={agentInfo}
            ecosystemId={chatEcosystemId}
            initialConversationId={conversationId || undefined}
            onConversationIdChange={setConversationId}
            surface="sidebar-chat"
            voiceSurface="sidebar-chat"
            presentationMode="text"
            conversationBinding={conversationId ? 'resumeById' : 'create'}
            featureFlags={{ curator: true, artifacts: true, toolDialogs: true }}
            height="100%"
          />
        ) : null}
      </Box>
    </Box>
  );
}


