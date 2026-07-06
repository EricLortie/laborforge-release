import { useCallback, useEffect, useRef, useState } from 'react'
import { createAudioVisualization, type AudioVisualizationService } from '../../services/audioVisualizationService'
import { createChatSession, type ChatSessionService } from '../../services/chatSessionService'
import type { ConversationContext } from '../../services/chatSessionService'
import { VoiceService, type VoiceConfig } from '../../services/voiceService'
import type { AudioRingState } from './AudioRing'


export interface UseVoiceChatOptions {
  agentId: number;
  ecosystemId: number;
  agentName: string;
  isPublicAgent?: boolean;
  context?: ConversationContext;
  disabled?: boolean;
  onConversationCreated?: (conversationId: number) => void;
  onStateChange?: (state: AudioRingState) => void;
}

export interface UseVoiceChatResult {
  ringState: AudioRingState;
  audioLevel: number;
  conversationId: number | null;
  error: string | null;
  isRecording: boolean;
  initialize: () => Promise<void>;
  startRecording: () => Promise<void>;
  stopRecording: () => Promise<void>;
  toggleRecording: () => Promise<void>;
  disconnect: () => void;
  reset: () => void;
}

/**
 * Shared voice-chat hook used by both landing-page `ChatBubble` and sidebar launcher.
 * Keeps behavior identical (init connection, then click toggles recording).
 */
export function useVoiceChat({
  agentId,
  ecosystemId,
  agentName,
  isPublicAgent = false,
  context,
  disabled = false,
  onConversationCreated,
  onStateChange,
}: UseVoiceChatOptions): UseVoiceChatResult {
  const [ringState, setRingState] = useState<AudioRingState>('idle');
  const [audioLevel, setAudioLevel] = useState(0);
  const [conversationId, setConversationId] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [isRecording, setIsRecording] = useState(false);

  const sessionRef = useRef<ChatSessionService | null>(null);
  const voiceServiceRef = useRef<VoiceService | null>(null);
  const audioVizRef = useRef<AudioVisualizationService | null>(null);
  const isInitializing = useRef(false);

  const disconnect = useCallback(() => {
    if (voiceServiceRef.current) {
      voiceServiceRef.current.disconnect();
      voiceServiceRef.current = null;
    }
    if (audioVizRef.current) {
      audioVizRef.current.dispose();
      audioVizRef.current = null;
    }
    sessionRef.current = null;
    setIsRecording(false);
    setAudioLevel(0);
  }, []);

  const reset = useCallback(() => {
    disconnect();
    setConversationId(null);
    setError(null);
    setRingState('idle');
  }, [disconnect]);

  // Cleanup on unmount
  useEffect(() => {
    return () => {
      disconnect();
    };
  }, [disconnect]);

  // Notify parent of state changes
  useEffect(() => {
    onStateChange?.(ringState);
  }, [ringState, onStateChange]);

  const initialize = useCallback(async () => {
    if (disabled) return;
    if (isInitializing.current || conversationId) return;

    isInitializing.current = true;
    setRingState('connecting');
    setError(null);

    try {
      const sessionContext: ConversationContext = context || {
        source: 'chat_bubble',
        source_url: window.location.pathname,
        source_component: 'ChatBubble',
        origin: 'user_initiated',
      };

      const session = createChatSession(
        agentId,
        ecosystemId,
        agentName,
        {
          onConversationCreated: (id) => {
            setConversationId(id);
            onConversationCreated?.(id);
          },
          onError: (err) => {
            setError(err);
            setRingState('error');
          },
        },
        isPublicAgent,
        sessionContext
      );
      sessionRef.current = session;

      const newConversationId = await session.createConversation();

      const voiceService = new VoiceService();
      voiceServiceRef.current = voiceService;

      const audioViz = createAudioVisualization({
        onLevelChange: (levels) => {
          setAudioLevel(levels.combined);
        },
      });
      audioVizRef.current = audioViz;

      voiceService.setOnStateChange((state) => {
        if (state.error) {
          setError(state.error);
          setRingState('error');
        } else if (state.isRecording) {
          setRingState('listening');
        } else if (state.isProcessing) {
          // When processing but not yet playing audio = thinking state
          // The 'speaking' state is set by onTtsStart below
          setRingState('processing');
        } else if (state.isConnected) {
          setRingState('idle');
        }
      });

      // TTS lifecycle - use 'speaking' state when audio is actually playing
      voiceService.setOnTtsStart(() => {
        setRingState('speaking');
      });
      voiceService.setOnTtsEnd(() => {
        setRingState('idle');
      });

      voiceService.setOnAudioLevel((level) => {
        setAudioLevel(level);
      });

      const voiceConfig: VoiceConfig = {
        conversationId: newConversationId,
        ecosystemId,
        agentId,
        agentName,
        isPublicAgent,
      };

      await voiceService.initialize(voiceConfig);
      setRingState('idle');
    } catch (err: any) {
      // Keep console.error (browser) for dev visibility, but don't throw.
      console.error('Failed to initialize voice chat:', err);
      setError(err?.message || 'Failed to connect');
      setRingState('error');
    } finally {
      isInitializing.current = false;
    }
  }, [
    agentId,
    ecosystemId,
    agentName,
    isPublicAgent,
    context,
    conversationId,
    disabled,
    onConversationCreated,
  ]);

  const startRecording = useCallback(async () => {
    if (disabled) return;
    if (!conversationId) {
      await initialize();
    }
    if (!voiceServiceRef.current) return;
    if (isRecording) return;

    try {
      if (audioVizRef.current) {
        await audioVizRef.current.startInputMonitoring();
      }
      await voiceServiceRef.current.startRecording();
      setIsRecording(true);
      setRingState('listening');
    } catch (err: any) {
      console.error('Failed to start recording:', err);
      setError('Microphone access denied');
      setRingState('error');
    }
  }, [conversationId, disabled, initialize, isRecording]);

  const stopRecording = useCallback(async () => {
    if (disabled) return;
    if (!voiceServiceRef.current) return;
    if (!isRecording) return;

    await voiceServiceRef.current.stopRecording();
    setIsRecording(false);
    setRingState('idle');
  }, [disabled, isRecording]);

  const toggleRecording = useCallback(async () => {
    if (disabled) return;
    // Preserve existing ChatBubble behavior:
    // First interaction initializes the voice session; subsequent interactions toggle recording.
    if (!conversationId) {
      await initialize();
      return;
    }
    if (isRecording) {
      await stopRecording();
      return;
    }
    await startRecording();
  }, [disabled, conversationId, initialize, isRecording, startRecording, stopRecording]);

  return {
    ringState,
    audioLevel,
    conversationId,
    error,
    isRecording,
    initialize,
    startRecording,
    stopRecording,
    toggleRecording,
    disconnect,
    reset,
  };
}


