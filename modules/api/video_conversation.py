"""
Video Conversation WebSocket

Real-time video conversation mode where:
1. User speaks (audio) → STT transcribes
2. Agent generates text response
3. Text → HeyGen video generation
4. Return video URL to display in chat

Similar to voice_websocket.py but returns videos instead of audio.
"""
import json
import logging
import asyncio
from typing import Dict, Any, Optional
from fastapi import APIRouter, WebSocket, WebSocketDisconnect, HTTPException
from sqlalchemy.orm import Session
import jwt

from modules.database import SessionLocal
from modules.models import User, Conversation, Agent, Message
from modules.services.voice_service import VoiceService
from modules.services.video_service import VideoService
from modules.conversations.graph_executor import ConversationGraphExecutor
from modules.api.auth import SECRET

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/video-conversation", tags=["video-conversation"])

# Session manager for video conversations
class VideoConversationManager:
    def __init__(self):
        self.active_connections: Dict[str, WebSocket] = {}
        self.session_data: Dict[str, Dict[str, Any]] = {}
        self.audio_buffers: Dict[str, bytearray] = {}
    
    async def connect(self, websocket: WebSocket, session_id: str):
        await websocket.accept()
        self.active_connections[session_id] = websocket
        self.session_data[session_id] = {}
        self.audio_buffers[session_id] = bytearray()
        logger.info(f"Video conversation connected: {session_id}")
    
    def disconnect(self, session_id: str):
        if session_id in self.active_connections:
            del self.active_connections[session_id]
        if session_id in self.session_data:
            # Close database session if exists
            if "db" in self.session_data[session_id]:
                self.session_data[session_id]["db"].close()
            del self.session_data[session_id]
        if session_id in self.audio_buffers:
            del self.audio_buffers[session_id]
        logger.info(f"Video conversation disconnected: {session_id}")
    
    async def send_message(self, session_id: str, message: Dict[str, Any]):
        if session_id in self.active_connections:
            websocket = self.active_connections[session_id]
            await websocket.send_text(json.dumps(message))
    
    def get_session(self, session_id: str) -> Optional[Dict[str, Any]]:
        return self.session_data.get(session_id)
    
    def buffer_audio(self, session_id: str, audio_chunk: bytes):
        if session_id in self.audio_buffers:
            self.audio_buffers[session_id].extend(audio_chunk)
    
    def get_buffered_audio(self, session_id: str) -> bytes:
        if session_id in self.audio_buffers:
            audio_data = bytes(self.audio_buffers[session_id])
            self.audio_buffers[session_id].clear()
            return audio_data
        return b""


manager = VideoConversationManager()


@router.websocket("/ws/{conversation_id}")
async def video_conversation_websocket(
    websocket: WebSocket,
    conversation_id: int,
):
    """
    Video conversation WebSocket endpoint.
    
    Flow:
    1. User sends audio
    2. STT transcribes to text
    3. Agent generates response text
    4. Video service generates avatar video
    5. Return video URL
    """
    # Extract auth token and ecosystem from query params
    query_params = dict(websocket.query_params)
    token = query_params.get("token")
    ecosystem_param = query_params.get("ecosystem")
    
    if not token or not ecosystem_param:
        await websocket.accept()
        await websocket.send_text(json.dumps({
            "type": "error",
            "message": "Missing token or ecosystem in query parameters"
        }))
        await websocket.close(code=4401)
        return

    try:
        payload = jwt.decode(token, SECRET, algorithms=["HS256"])
        user_id = int(payload.get("sub"))
    except Exception:
        await websocket.accept()
        await websocket.send_text(json.dumps({
            "type": "error",
            "message": "Invalid token"
        }))
        await websocket.close(code=4401)
        return

    try:
        ecosystem_id = int(ecosystem_param)
    except ValueError:
        await websocket.accept()
        await websocket.send_text(json.dumps({
            "type": "error",
            "message": "Invalid ecosystem ID"
        }))
        await websocket.close(code=4400)
        return

    session_id = f"video_conv_{ecosystem_id}_{conversation_id}_{user_id}"
    await manager.connect(websocket, session_id)
    
    try:
        # Initialize session components
        session_data = manager.get_session(session_id)
        if not session_data:
            raise HTTPException(status_code=500, detail="Failed to initialize video session")
        
        # Get conversation and agent
        db = SessionLocal()
        try:
            # Validate user
            user = db.query(User).filter(User.id == user_id, User.is_active == True).first()
            if not user:
                raise HTTPException(status_code=401, detail="User not found or inactive")
            
            conversation = db.query(Conversation).filter(
                Conversation.id == conversation_id,
                Conversation.ecosystem_id == ecosystem_id
            ).first()
            
            if not conversation:
                raise HTTPException(status_code=404, detail="Conversation not found")
            
            agent = db.query(Agent).filter(Agent.id == conversation.agent_id).first()
            if not agent:
                raise HTTPException(status_code=404, detail="Agent not found")
            
            # Initialize services
            voice_service = VoiceService(ecosystem_id)
            video_service = VideoService(ecosystem_id)
            
            # Store in session
            session_data.update({
                "voice_service": voice_service,
                "video_service": video_service,
                "agent": agent,
                "conversation": conversation,
                "user": user,
                "db": db
            })
            
            # Send initialization confirmation
            await manager.send_message(session_id, {
                "type": "initialized",
                "conversation_id": conversation_id,
                "agent_name": agent.name,
                "mode": "video",
                "status": "ready"
            })
            
        except Exception as e:
            logger.error(f"Failed to initialize video conversation session: {e}")
            await manager.send_message(session_id, {
                "type": "error",
                "message": f"Initialization failed: {str(e)}"
            })
            return
        
        # Main message processing loop
        while True:
            try:
                message = await websocket.receive()
                
                if message["type"] == "websocket.receive":
                    if "bytes" in message and message.get("bytes") is not None:
                        # Buffer audio chunk
                        manager.buffer_audio(session_id, message["bytes"])
                    elif "text" in message and message.get("text") is not None:
                        # Handle text commands
                        data = json.loads(message["text"])
                        
                        if data.get("type") == "end_utterance":
                            # Process buffered audio
                            await handle_video_conversation_turn(session_id)
                        elif data.get("type") == "poll_video_status":
                            # Poll for video status
                            await handle_video_status_poll(session_id, data.get("video_id"))
                        else:
                            await handle_text_command(session_id, data)
                
            except WebSocketDisconnect:
                logger.info(f"WebSocket disconnected for session {session_id}")
                break
            except Exception as e:
                if "disconnect" in str(e).lower() and "receive" in str(e).lower():
                    logger.info(f"Stopping WS loop after disconnect for session {session_id}")
                    break
                logger.error(f"Video conversation WebSocket error: {e}")
                try:
                    await manager.send_message(session_id, {
                        "type": "error",
                        "message": str(e)
                    })
                except Exception:
                    manager.disconnect(session_id)
                    break
    
    except Exception as e:
        logger.error(f"Video conversation WebSocket connection error: {e}")
    finally:
        manager.disconnect(session_id)


async def handle_video_conversation_turn(session_id: str):
    """
    Handle one turn of video conversation:
    1. STT: Transcribe user audio
    2. Agent: Generate text response
    3. Video: Generate avatar video
    4. Return: Send video URL (or status if still processing)
    """
    session_data = manager.get_session(session_id)
    if not session_data:
        return
    
    try:
        voice_service = session_data["voice_service"]
        video_service = session_data["video_service"]
        agent = session_data["agent"]
        conversation = session_data["conversation"]
        user = session_data["user"]
        db = session_data["db"]
        
        # Get buffered audio
        audio_data = manager.get_buffered_audio(session_id)
        if not audio_data:
            await manager.send_message(session_id, {
                "type": "error",
                "message": "No audio data received"
            })
            return
        
        # Step 1: Transcribe audio (STT)
        await manager.send_message(session_id, {
            "type": "status",
            "status": "transcribing"
        })
        
        transcription_result = await voice_service.transcribe_audio(
            audio_data=audio_data,
            sample_rate=16000
        )
        
        if not transcription_result.get("success"):
            await manager.send_message(session_id, {
                "type": "error",
                "message": f"Transcription failed: {transcription_result.get('error_message')}"
            })
            return
        
        user_text = transcription_result["transcript"]
        
        # Send transcription to client
        await manager.send_message(session_id, {
            "type": "transcription",
            "text": user_text
        })
        
        # Step 2: Generate agent response
        await manager.send_message(session_id, {
            "type": "status",
            "status": "thinking"
        })

        executor = ConversationGraphExecutor(db)
        async for _chunk in executor.execute_turn(
            conversation=conversation,
            user_message=user_text,
            user=user,
            metadata={
                "mode": "video_conversation",
                "content_type": "text",
            },
        ):
            pass

        agent_message = (
            db.query(Message)
            .filter(Message.conversation_id == conversation.id, Message.role == "assistant")
            .order_by(Message.created_at.desc())
            .first()
        )
        agent_text = agent_message.content if agent_message else ""
        
        # Send agent text immediately
        await manager.send_message(session_id, {
            "type": "agent_text",
            "text": agent_text,
            "message_id": agent_message.id
        })
        
        # Step 3: Generate video
        await manager.send_message(session_id, {
            "type": "status",
            "status": "generating_video"
        })
        
        video_result = await video_service.generate_video(
            text=agent_text,
            agent_id=agent.id,
            conversation_id=conversation.id
        )
        
        if video_result["success"]:
            # Update message with video metadata
            agent_message.message_metadata = agent_message.message_metadata or {}
            agent_message.message_metadata.update({
                "video_id": video_result["video_id"],
                "video_url": video_result.get("video_url"),
                "video_status": video_result["status"],
                "mode": "video_conversation"
            })
            db.commit()
            
            # Send video result
            await manager.send_message(session_id, {
                "type": "video_ready" if video_result["status"] == "completed" else "video_processing",
                "video_id": video_result["video_id"],
                "video_url": video_result.get("video_url"),
                "thumbnail_url": video_result.get("thumbnail_url"),
                "status": video_result["status"],
                "message_id": agent_message.id,
                "estimated_wait_seconds": 120  # 2 minutes estimate for HeyGen
            })
        else:
            await manager.send_message(session_id, {
                "type": "error",
                "message": f"Video generation failed: {video_result.get('error_message')}"
            })
    
    except Exception as e:
        logger.error(f"Error in video conversation turn: {e}", exc_info=True)
        await manager.send_message(session_id, {
            "type": "error",
            "message": f"Error processing turn: {str(e)}"
        })


async def handle_video_status_poll(session_id: str, video_id: str):
    """Poll video generation status"""
    session_data = manager.get_session(session_id)
    if not session_data:
        return
    
    try:
        video_service = session_data["video_service"]
        
        status_result = await video_service.get_video_status(video_id)
        
        await manager.send_message(session_id, {
            "type": "video_status_update",
            "video_id": video_id,
            "status": status_result["status"],
            "video_url": status_result.get("video_url"),
            "thumbnail_url": status_result.get("thumbnail_url"),
            "error_message": status_result.get("error_message")
        })
    
    except Exception as e:
        logger.error(f"Error polling video status: {e}")
        await manager.send_message(session_id, {
            "type": "error",
            "message": f"Error checking video status: {str(e)}"
        })


async def handle_text_command(session_id: str, data: Dict[str, Any]):
    """Handle text commands (e.g., cancel, settings)"""
    command = data.get("command")
    
    if command == "ping":
        await manager.send_message(session_id, {
            "type": "pong"
        })
    elif command == "cancel":
        await manager.send_message(session_id, {
            "type": "cancelled"
        })
    else:
        logger.warning(f"Unknown command: {command}")


