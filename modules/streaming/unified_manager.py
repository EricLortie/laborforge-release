"""
Unified Streaming Manager

Integrates streaming state management, provider adapters, and ecosystem context
for consistent streaming across all providers while preserving tool usage and LangChain scalability.
"""

import logging
import json
import uuid
from typing import Dict, Any, Optional, List, Iterator
from datetime import datetime

from modules.streaming.unified_state import UnifiedStreamingState, streaming_state_manager
from modules.streaming.provider_adapters import adapter_factory
# Removed EnhancedToolManager to avoid DB session requirement at import time
from modules.cascading_config import CascadingConfigManager

logger = logging.getLogger(__name__)

class UnifiedStreamingManager:
    """Unified streaming manager for all providers with ecosystem integration."""
    
    def __init__(self):
        # Do not instantiate components that require DB sessions at import time
        self.config_manager = CascadingConfigManager()
        self.active_sessions: Dict[str, UnifiedStreamingState] = {}
        self.db_session_factory = None  # Set by conversation API
    
    def create_streaming_session(self, 
                               provider: str, 
                               model: str,
                               agent_id: Optional[int] = None,
                               ecosystem_id: Optional[int] = None,
                               tool_configs: Optional[List[Dict[str, Any]]] = None) -> str:
        """Create new streaming session with ecosystem context."""
        session_id = str(uuid.uuid4())
        
        # Create streaming state
        state = streaming_state_manager.create_state(
            session_id=session_id,
            provider=provider,
            model=model,
            agent_id=agent_id,
            ecosystem_id=ecosystem_id
        )
        
        # Set ecosystem context if available
        if ecosystem_id:
            self._set_ecosystem_context(state, ecosystem_id, tool_configs)
        
        self.active_sessions[session_id] = state
        logger.info(f"Created streaming session {session_id} for {provider}:{model}")
        
        return session_id
    
    def _set_ecosystem_context(self, state: UnifiedStreamingState, ecosystem_id: int, tool_configs: Optional[List[Dict[str, Any]]] = None):
        """Set ecosystem context for streaming state."""
        try:
            # Get ecosystem prompt via cascading config
            ecosystem_prompt = self.config_manager.get_ecosystem_prompt(ecosystem_id)
            
            # Agent instructions can be fetched by caller; default to empty here to avoid DB coupling
            agent_instructions = ""
            
            # Use provided tool configurations if available; otherwise leave empty
            safe_tool_configs: List[Dict[str, Any]] = tool_configs or []
            
            # Set context in streaming state
            state.set_ecosystem_context(
                ecosystem_prompt=ecosystem_prompt,
                agent_instructions=agent_instructions,
                tool_configs=safe_tool_configs
            )
            
            logger.debug(f"Set ecosystem context for session: {len(ecosystem_prompt)} chars, {len(safe_tool_configs)} tools")
            
        except Exception as e:
            logger.error(f"Error setting ecosystem context: {e}")
    
    def process_stream(self, 
                     session_id: str, 
                     raw_stream: Iterator[Any],
                     provider: str,
                     tool_configs: Optional[List[Dict[str, Any]]] = None) -> Iterator[Dict[str, Any]]:
        """Process raw stream with unified formatting."""
        state = self.active_sessions.get(session_id)
        if not state:
            raise ValueError(f"Session {session_id} not found")
        
        # Create adapter for provider
        adapter = adapter_factory.create_adapter(provider, tool_configs)
        
        # Process stream through adapter
        for standardized_chunk in adapter.process_stream(raw_stream):
            # Update streaming state
            state.update_from_chunk(standardized_chunk)
            
            # Add session metadata
            standardized_chunk['session_id'] = session_id
            standardized_chunk['ecosystem_id'] = state.ecosystem_id
            standardized_chunk['agent_id'] = state.agent_id
            
            yield standardized_chunk
        
        # Send end chunk
        end_chunk = {
            'type': 'end',
            'session_id': session_id,
            'final_message': state.get_final_message(),
            'timestamp': datetime.now().isoformat()
        }
        yield end_chunk
        
        # Clean up session
        self.end_session(session_id)
    
    def update_session_from_chunk(self, session_id: str, chunk: Dict[str, Any]) -> None:
        """Update session state from chunk."""
        state = self.active_sessions.get(session_id)
        if state:
            state.update_from_chunk(chunk)
        else:
            logger.warning(f"Session {session_id} not found for chunk update")
    
    def get_session_state(self, session_id: str) -> Optional[UnifiedStreamingState]:
        """Get session state."""
        return self.active_sessions.get(session_id)
    
    def end_session(self, session_id: str) -> None:
        """End streaming session."""
        if session_id in self.active_sessions:
            state = self.active_sessions[session_id]
            state.is_streaming = False
            
            # Remove from global manager
            streaming_state_manager.remove_state(session_id)
            
            # Remove from local sessions
            del self.active_sessions[session_id]
            
            logger.info(f"Ended streaming session: {session_id}")
    
    def get_session_summary(self, session_id: str) -> Optional[Dict[str, Any]]:
        """Get session summary."""
        state = self.active_sessions.get(session_id)
        if state:
            return {
                'session_id': session_id,
                'provider': state.provider,
                'model': state.model,
                'agent_id': state.agent_id,
                'ecosystem_id': state.ecosystem_id,
                'is_streaming': state.is_streaming,
                'streaming_summary': state.get_streaming_summary(),
                'final_message': state.get_final_message() if not state.is_streaming else None
            }
        return None
    
    def get_active_sessions(self) -> List[str]:
        """Get list of active session IDs."""
        return list(self.active_sessions.keys())
    
    def get_global_summary(self) -> Dict[str, Any]:
        """Get global streaming summary."""
        return {
            'active_sessions': len(self.active_sessions),
            'session_ids': list(self.active_sessions.keys()),
            'session_summaries': {
                session_id: self.get_session_summary(session_id)
                for session_id in self.active_sessions.keys()
            },
            'global_summary': streaming_state_manager.get_global_summary()
        }
    
    def set_db_session_factory(self, db_factory):
        """Set database session factory for persistence."""
        self.db_session_factory = db_factory
        logger.info("Database session factory set for streaming manager")
    
    def finalize_session(self, session_id: str) -> Optional[Dict[str, Any]]:
        """Finalize streaming session and save to database."""
        state = self.active_sessions.get(session_id)
        if not state or not self.db_session_factory:
            logger.warning(f"Cannot finalize session {session_id}: missing state or db factory")
            logger.warning(f"State exists: {state is not None}, DB factory exists: {self.db_session_factory is not None}")
            return None
            
        try:
            logger.info(f"Finalizing streaming session {session_id} with conversation_id={state.conversation_id}, agent_id={state.agent_id}")
            
            # Get final state data
            final_data = state.finalize_for_database()
            logger.info(f"Final data prepared: content_length={len(final_data.get('content', ''))}, has_tool_calls={final_data.get('has_tool_calls', False)}")
            
            # Save to database using existing Message model
            if state.conversation_id and state.agent_id:
                from modules.api.conversations import _save_streaming_response_to_db
                message = _save_streaming_response_to_db(
                    conversation_id=state.conversation_id,
                    agent_id=state.agent_id,
                    final_data=final_data,
                    db_session=self.db_session_factory()
                )
                
                # Clean up session
                del self.active_sessions[session_id]
                
                logger.info(f"Successfully saved streaming response to database: message_id={message.id}")
                return {"message_id": message.id, "success": True}
            else:
                logger.warning(f"Cannot save streaming response: missing conversation_id={state.conversation_id} or agent_id={state.agent_id}")
                return {"success": False, "error": "Missing conversation_id or agent_id"}
                
        except Exception as e:
            logger.error(f"Error finalizing streaming session {session_id}: {e}", exc_info=True)
            return {"success": False, "error": str(e)}
    
    def set_session_database_context(self, session_id: str, conversation_id: int, 
                                   user_id: int, source_agent_id: Optional[int] = None,
                                   target_agent_id: Optional[int] = None,
                                   conversation_type: str = "user-agent"):
        """Set database context for a streaming session."""
        state = self.active_sessions.get(session_id)
        if not state:
            logger.warning(f"Session {session_id} not found for database context")
            return False
            
        state.conversation_id = conversation_id
        state.user_id = user_id
        state.source_agent_id = source_agent_id
        state.target_agent_id = target_agent_id
        state.conversation_type = conversation_type
        
        logger.info(f"Set database context for session {session_id}: conversation={conversation_id}, type={conversation_type}")
        return True

class LangChainStreamingIntegration:
    """Integration layer for LangChain streaming with tool usage."""
    
    def __init__(self, streaming_manager: UnifiedStreamingManager):
        self.streaming_manager = streaming_manager
    
    def create_langchain_stream(self, 
                               session_id: str,
                               agent_executor,
                               conversation_context: str,
                               tool_configs: List[Dict[str, Any]]) -> Iterator[Dict[str, Any]]:
        """Create LangChain stream with tool integration."""
        state = self.streaming_manager.get_session_state(session_id)
        if not state:
            raise ValueError(f"Session {session_id} not found")
        
        # Set LangChain session
        langchain_session_id = f"langchain_{session_id}"
        state.set_langchain_session(langchain_session_id, [])
        
        try:
            # Stream from LangChain agent
            if hasattr(agent_executor, 'stream'):
                for chunk in agent_executor.stream({"input": conversation_context}):
                    # Process LangChain chunk(s)
                    processed_chunks = self._process_langchain_chunk(chunk, state, tool_configs)
                    for processed_chunk in processed_chunks:
                        yield processed_chunk
            else:
                # Fallback to invoke
                result = agent_executor.invoke({"input": conversation_context})
                yield {
                    'type': 'content',
                    'content': str(result),
                    'session_id': session_id,
                    'provider': state.provider,
                    'timestamp': datetime.now().isoformat()
                }
        
        except Exception as e:
            logger.error(f"Error in LangChain streaming: {e}")
            yield {
                'type': 'error',
                'error': str(e),
                'session_id': session_id,
                'provider': state.provider,
                'timestamp': datetime.now().isoformat()
            }
    
    def _process_langchain_chunk(self, chunk: Any, state: UnifiedStreamingState, tool_configs: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Process LangChain chunk with tool integration and return list of standardized chunks."""
        chunks: List[Dict[str, Any]] = []
        if isinstance(chunk, dict):
            chunk_type = chunk.get('type', 'content')
            
            if chunk_type == 'content':
                chunks.append({
                    'type': 'content',
                    'content': chunk.get('content', ''),
                    'session_id': state.langchain_session_id,
                    'provider': state.provider,
                    'timestamp': datetime.now().isoformat()
                })
            
            elif chunk_type == 'intermediate_steps':
                # Process tool usage from intermediate steps
                intermediate_steps = chunk.get('intermediate_steps', [])
                state.set_langchain_session(state.langchain_session_id, intermediate_steps)
                
                # Extract tool usage from steps
                for step in intermediate_steps:
                    if isinstance(step, tuple) and len(step) == 2:
                        action, observation = step
                        
                        if hasattr(action, 'tool'):
                            chunks.append({
                                'type': 'tool_usage',
                                'tool': action.tool,
                                'tool_input': getattr(action, 'tool_input', ''),
                                'result': observation,
                                'status': 'completed',
                                'meta': {
                                    'tool_name': action.tool,
                                    'tool_input': getattr(action, 'tool_input', ''),
                                    'tool_output': observation
                                },
                                'session_id': state.langchain_session_id,
                                'provider': state.provider,
                                'timestamp': datetime.now().isoformat()
                            })
                
                chunks.append({
                    'type': 'metadata',
                    'metadata': {
                        'intermediate_steps': intermediate_steps,
                        'tool_configs': tool_configs
                    },
                    'session_id': state.langchain_session_id,
                    'provider': state.provider,
                    'timestamp': datetime.now().isoformat()
                })
        
        elif isinstance(chunk, str):
            chunks.append({
                'type': 'content',
                'content': chunk,
                'session_id': state.langchain_session_id,
                'provider': state.provider,
                'timestamp': datetime.now().isoformat()
            })
        
        return chunks
    
# Global streaming manager
unified_streaming_manager = UnifiedStreamingManager()
langchain_integration = LangChainStreamingIntegration(unified_streaming_manager) 