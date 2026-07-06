"""
Sprite Avatar Service

Service for generating sprite-based avatars with multi-layer composition.
Fully programmatic pipeline: LLM design → AI image generation → avatar package.
"""

import logging
import io
import json
import asyncio
from typing import Dict, Any, Optional, List
from datetime import datetime, timezone
from sqlalchemy.orm import Session
from sqlalchemy import select

logger = logging.getLogger(__name__)


class SpriteAvatarService:
    """
    Service for creating and managing sprite-based avatars.
    
    Pipeline:
    1. Generate design description (LLM analyzes agent persona)
    2. Generate avatar layers (AI image generation)
    3. Process layers (background removal, optimization)
    4. Create avatar package (save to storage + DB)
    """
    
    def __init__(self, db: Session):
        self.db = db
    
    def _get_sprite_design_prompt(self, agent: Any, style_str: str, ecosystem_id: int) -> str:
        """Get sprite design prompt from cascading config with fallback."""
        try:
            from modules.cascading_config import CascadingConfigManager
            from modules.database import SessionLocal
            
            sync_db = SessionLocal()
            try:
                config_manager = CascadingConfigManager(sync_db)
                template = config_manager.get_system_prompt_template(
                    template_key="avatar.sprite_design",
                    ecosystem_id=ecosystem_id,
                    agent_name=agent.name,
                    agent_persona=agent.persona or 'N/A',
                    agent_role=agent.instructions[:500] if agent.instructions else 'General assistant',
                    style_preferences=style_str
                )
                if template:
                    return template
            finally:
                sync_db.close()
        except Exception as e:
            logger.warning(f"Failed to get sprite design prompt from config: {e}")
        
        # Fallback prompt
        return f"""Design a 2D character for an AI agent.

Agent: {agent.name}
Persona: {agent.persona or 'N/A'}
Role: {agent.instructions[:500] if agent.instructions else 'General assistant'}
Style: {style_str}

Create a detailed character design for AI image generation.

Return JSON:
{{
  "design_description": "Complete visual description for image generation",
  "reasoning": "Why this design matches the persona",
  "color_palette": ["#hex1", "#hex2", "#hex3"],
  "key_features": ["feature1", "feature2"],
  "style_tags": ["tag1", "tag2"]
}}"""
    
    async def execute_self_design(
        self,
        agent_id: int,
        ecosystem_id: int,
        style_preferences: List[str],
        approval_required: bool = True
    ) -> Dict[str, Any]:
        """
        Execute complete avatar self-design workflow.
        
        Args:
            agent_id: Agent ID
            ecosystem_id: Ecosystem ID
            style_preferences: Style tags (e.g., ["anime", "professional"])
            approval_required: Whether user approval needed
        
        Returns:
            Dictionary with avatar_id, design, layers, status
        """
        try:
            logger.info(f"Starting avatar self-design for agent {agent_id}")
            
            # Import here to avoid circular dependencies
            from modules.models import Agent, AgentAvatar
            
            # Get agent
            result = await self.db.execute(
                select(Agent).where(Agent.id == agent_id)
            )
            agent = result.scalars().first()
            
            if not agent:
                return {
                    "status": "error",
                    "error": f"Agent {agent_id} not found"
                }
            
            # Step 1: Generate design description
            logger.info(f"Generating design description for agent {agent_id}")
            design = await self.generate_design_description(
                agent=agent,
                style_preferences=style_preferences
            )
            
            if design.get("status") == "error":
                return design
            
            # Step 2: Generate avatar layers
            logger.info(f"Generating avatar layers for agent {agent_id}")
            layers = await self.generate_avatar_layers(
                design=design,
                ecosystem_id=ecosystem_id
            )
            
            if layers.get("status") == "error":
                return layers
            
            # Step 3: Process layers (background removal, optimization)
            logger.info(f"Processing avatar layers for agent {agent_id}")
            processed_layers = await self.process_layers(
                layers=layers.get("layers", {})
            )
            
            if processed_layers.get("status") == "error":
                return processed_layers
            
            # Step 4: Create avatar package
            logger.info(f"Creating avatar package for agent {agent_id}")
            avatar_id = await self.create_avatar_package(
                agent_id=agent_id,
                ecosystem_id=ecosystem_id,
                layers=processed_layers.get("layers", {}),
                design=design
            )
            
            if isinstance(avatar_id, dict) and avatar_id.get("status") == "error":
                return avatar_id
            
            # Get avatar for preview URL
            avatar_result = await self.db.execute(
                select(AgentAvatar).where(AgentAvatar.id == avatar_id)
            )
            avatar = avatar_result.scalars().first()
            
            # Update agent's avatar_enabled if not approval required
            if not approval_required:
                agent.avatar_enabled = True
                await self.db.commit()
            
            return {
                "status": "success",
                "avatar_id": avatar_id,
                "design": design,
                "layers": processed_layers.get("layers", {}),
                "preview_url": avatar.preview_url if avatar else None,
                "processing_status": "ready" if not approval_required else "pending_approval"
            }
        
        except Exception as e:
            logger.error(f"Avatar self-design failed: {str(e)}", exc_info=True)
            return {
                "status": "error",
                "error": f"Avatar generation failed: {str(e)}"
            }
    
    async def generate_design_description(
        self,
        agent: Any,
        style_preferences: List[str]
    ) -> Dict[str, Any]:
        """
        Use LLM to generate avatar design based on agent's persona.
        
        Args:
            agent: Agent database model
            style_preferences: Style tags
        
        Returns:
            Dictionary with design_description, color_palette, key_features, style_tags
        """
        try:
            from modules.providers.unified_model_resolver import UnifiedModelResolver, ModelResolutionScope
            from modules.providers.litellm_unified import LiteLLMUnifiedProvider
            
            # Use UnifiedModelResolver to get the text generation model
            resolver = UnifiedModelResolver()
            scope = ModelResolutionScope(
                ecosystem_id=agent.ecosystem_id,
                capability="text_generation"
            )
            call_spec = resolver.resolve_model(scope)
            
            if not call_spec or not call_spec.litellm_model:
                return {
                    "status": "error",
                    "error": "Text generation model not configured for this ecosystem"
                }
            
            # Create design prompt from cascading config
            style_str = ", ".join(style_preferences)
            prompt = self._get_sprite_design_prompt(
                agent=agent,
                style_str=style_str,
                ecosystem_id=agent.ecosystem_id
            )
            
            provider = LiteLLMUnifiedProvider(
                provider=call_spec.provider_key,
                ecosystem_id=agent.ecosystem_id,
                agent_id=agent.id,
                runtime_call_spec=call_spec,
            )
            # Wrap in call_context so the global litellm cost callback
            # writes a primary-attributed UnifiedCostRecord. provider.agent_id
            # is set on the instance but only the in-class metering reads it;
            # the litellm callback reads from the call_context ContextVar.
            from modules.providers.litellm_cost_callback import call_context

            with call_context(
                ecosystem_id=agent.ecosystem_id,
                agent_id=agent.id,
                operation="avatar.sprite_design",
            ):
                response = await provider.acompletion(
                    messages=[{"role": "user", "content": prompt}],
                    operation="sprite_design_generation",
                    request_metadata={"style_preferences": style_preferences},
                )
            
            design_text = response.choices[0].message.content
            
            # Parse JSON response
            design_text = design_text.strip()
            if design_text.startswith("```json"):
                design_text = design_text[7:]
            if design_text.startswith("```"):
                design_text = design_text[3:]
            if design_text.endswith("```"):
                design_text = design_text[:-3]
            design_text = design_text.strip()
            
            design = json.loads(design_text)
            
            logger.info(f"Generated design for agent {agent.id}: {design.get('reasoning', '')[:100]}")
            
            return design
        
        except Exception as e:
            logger.error(f"Design generation failed: {str(e)}", exc_info=True)
            return {
                "status": "error",
                "error": f"Design generation failed: {str(e)}"
            }
    
    async def generate_avatar_layers(
        self,
        design: Dict[str, Any],
        ecosystem_id: int
    ) -> Dict[str, Any]:
        """
        Generate all avatar layer images using AI image generation.
        
        Args:
            design: Design description from LLM
            ecosystem_id: Ecosystem ID
        
        Returns:
            Dictionary with layers (raw image bytes)
        """
        try:
            from modules.providers.unified_model_resolver import UnifiedModelResolver, ModelResolutionScope
            
            # Use UnifiedModelResolver to get the image generation model
            resolver = UnifiedModelResolver()
            scope = ModelResolutionScope(
                ecosystem_id=ecosystem_id,
                capability="image_generation"
            )
            call_spec = resolver.resolve_model(scope)
            
            if not call_spec or not call_spec.litellm_model:
                return {
                    "status": "error",
                    "error": "Image generation not configured. Please configure in Settings > Model Configuration."
                }

            ensure_litellm_provider_ready(
                ecosystem_id=ecosystem_id,
                provider=getattr(call_spec, "provider_key", None),
                model=call_spec.litellm_model,
            )
            
            base_description = design.get("design_description", "")
            style_tags = ", ".join(design.get("style_tags", []))
            
            layers = {}
            
            # Generate each layer
            layer_specs = [
                ("body", f"{base_description}, full body portrait, standing pose, white background, {style_tags}, high quality", "512x768"),
                ("face_neutral", f"Close-up face portrait, {base_description}, neutral expression, white background, {style_tags}", "256x256"),
                ("face_happy", f"Close-up face portrait, {base_description}, happy smiling expression, white background, {style_tags}", "256x256"),
                ("face_sad", f"Close-up face portrait, {base_description}, sad expression, white background, {style_tags}", "256x256"),
                ("face_thinking", f"Close-up face portrait, {base_description}, thoughtful expression, white background, {style_tags}", "256x256"),
                ("face_excited", f"Close-up face portrait, {base_description}, excited expression, white background, {style_tags}", "256x256"),
                ("mouth_closed", f"Mouth closeup, {base_description}, closed mouth, white background, {style_tags}", "128x128"),
                ("mouth_a", f"Mouth closeup, {base_description}, mouth open saying 'ah' sound, white background, {style_tags}", "128x128"),
                ("mouth_e", f"Mouth closeup, {base_description}, mouth saying 'ee' sound, white background, {style_tags}", "128x128"),
                ("mouth_i", f"Mouth closeup, {base_description}, mouth saying 'ee' sound narrow, white background, {style_tags}", "128x128"),
                ("mouth_o", f"Mouth closeup, {base_description}, mouth open round saying 'oh' sound, white background, {style_tags}", "128x128"),
                ("mouth_u", f"Mouth closeup, {base_description}, mouth pursed saying 'oo' sound, white background, {style_tags}", "128x128"),
                ("eyes_open", f"Eyes closeup, {base_description}, eyes wide open, white background, {style_tags}", "128x128"),
                ("eyes_closed", f"Eyes closeup, {base_description}, eyes closed, white background, {style_tags}", "128x128"),
                ("eyes_half", f"Eyes closeup, {base_description}, eyes half open relaxed, white background, {style_tags}", "128x128"),
            ]
            
            logger.info(f"Generating {len(layer_specs)} avatar layers...")
            
            # Generate layers concurrently (with rate limiting)
            for layer_name, prompt, size in layer_specs:
                try:
                    logger.info(f"Generating layer: {layer_name}")
                    
                    # Call image generation
                    image_data = await self._generate_single_image(
                        call_spec=call_spec,
                        ecosystem_id=ecosystem_id,
                        prompt=prompt,
                        size=size
                    )
                    
                    if image_data:
                        layers[layer_name] = image_data
                        logger.info(f"Generated layer {layer_name}: {len(image_data)} bytes")
                    else:
                        logger.warning(f"Failed to generate layer: {layer_name}")
                    
                    # Small delay to avoid rate limiting
                    await asyncio.sleep(0.5)
                
                except Exception as e:
                    logger.error(f"Error generating layer {layer_name}: {str(e)}")
                    # Continue with other layers
            
            if len(layers) < 5:  # Need at least basic layers
                return {
                    "status": "error",
                    "error": f"Only generated {len(layers)} of {len(layer_specs)} layers. Image generation may be failing."
                }
            
            return {
                "status": "success",
                "layers": layers
            }
        
        except Exception as e:
            logger.error(f"Layer generation failed: {str(e)}", exc_info=True)
            return {
                "status": "error",
                "error": f"Layer generation failed: {str(e)}"
            }
    
    async def _generate_single_image(
        self,
        call_spec: Any,
        ecosystem_id: int,
        prompt: str,
        size: str
    ) -> Optional[bytes]:
        """Generate a single image and return bytes."""
        try:
            import base64
            import aiohttp
            from modules.providers.litellm_unified import LiteLLMUnifiedProvider

            provider = LiteLLMUnifiedProvider(
                provider=call_spec.provider_key,
                ecosystem_id=ecosystem_id,
                runtime_call_spec=call_spec,
            )
            
            result = await provider.aimage_generation(
                prompt=prompt,
                size=size,
                n=1,
                operation="sprite_layer_generation",
                request_metadata={"size": size},
            )
            
            # Extract image data
            image_data = None
            
            if isinstance(result, dict):
                if 'data' in result and len(result['data']) > 0:
                    b64_json = result['data'][0].get('b64_json')
                    image_url = result['data'][0].get('url')
                    
                    if b64_json:
                        image_data = base64.b64decode(b64_json)
                    elif image_url:
                        async with aiohttp.ClientSession() as session:
                            async with session.get(image_url) as resp:
                                if resp.status == 200:
                                    image_data = await resp.read()
            
            elif hasattr(result, 'data') and len(result.data) > 0:
                b64_json = getattr(result.data[0], 'b64_json', None)
                image_url = getattr(result.data[0], 'url', None)
                
                if b64_json:
                    image_data = base64.b64decode(b64_json)
                elif image_url:
                    async with aiohttp.ClientSession() as session:
                        async with session.get(image_url) as resp:
                            if resp.status == 200:
                                image_data = await resp.read()
            
            return image_data
        
        except Exception as e:
            logger.error(f"Single image generation failed: {str(e)}")
            return None
    
    async def process_layers(
        self,
        layers: Dict[str, bytes]
    ) -> Dict[str, Any]:
        """
        Post-process avatar layers: background removal and optimization.
        
        Args:
            layers: Dictionary of layer_name -> image bytes
        
        Returns:
            Dictionary with processed layers
        """
        try:
            from PIL import Image
            # Try to import rembg, but make it optional
            try:
                from rembg import remove
                has_rembg = True
            except ImportError:
                logger.warning("rembg not installed, skipping background removal")
                has_rembg = False
            
            processed = {}
            
            for layer_name, image_data in layers.items():
                try:
                    # Load image
                    img = Image.open(io.BytesIO(image_data))
                    
                    # Convert to RGBA if not already
                    if img.mode != 'RGBA':
                        img = img.convert('RGBA')
                    
                    # Remove background if rembg available
                    if has_rembg:
                        img_no_bg = remove(img)
                    else:
                        img_no_bg = img  # Skip if not available
                    
                    # Resize to target dimensions
                    if "body" in layer_name:
                        target_size = (400, 600)
                    elif "face" in layer_name:
                        target_size = (256, 256)
                    else:  # mouth, eyes
                        target_size = (128, 128)
                    
                    img_resized = img_no_bg.resize(target_size, Image.Resampling.LANCZOS)
                    
                    # Save as optimized PNG
                    buffer = io.BytesIO()
                    img_resized.save(buffer, format="PNG", optimize=True)
                    processed[layer_name] = buffer.getvalue()
                    
                    logger.info(f"Processed layer {layer_name}: {len(processed[layer_name])} bytes")
                
                except Exception as e:
                    logger.error(f"Error processing layer {layer_name}: {str(e)}")
                    # Keep original if processing fails
                    processed[layer_name] = image_data
            
            return {
                "status": "success",
                "layers": processed
            }
        
        except Exception as e:
            logger.error(f"Layer processing failed: {str(e)}", exc_info=True)
            return {
                "status": "error",
                "error": f"Layer processing failed: {str(e)}"
            }
    
    async def create_avatar_package(
        self,
        agent_id: int,
        ecosystem_id: int,
        layers: Dict[str, bytes],
        design: Dict[str, Any]
    ) -> int:
        """
        Create avatar package: upload layers to storage and save to database.
        
        Args:
            agent_id: Agent ID
            ecosystem_id: Ecosystem ID
            layers: Processed layer images
            design: Design description
        
        Returns:
            Avatar ID
        """
        try:
            from modules.models import AgentAvatar
            from modules.services.file_storage_service import FileStorageService
            
            storage = FileStorageService(self.db, ecosystem_id)
            
            # Upload all layers
            layer_urls = {}
            for layer_name, image_data in layers.items():
                try:
                    # Wrap bytes in BytesIO for file upload
                    import io
                    file_obj = io.BytesIO(image_data)
                    file_obj.name = f"avatar_{agent_id}_{layer_name}.png"
                    
                    result = await storage.upload_file(
                        file_data=file_obj,
                        filename=f"avatar_{agent_id}_{layer_name}.png",
                        content_type="image/png",
                        metadata={"avatar_layer": layer_name, "agent_id": str(agent_id)},
                        kind="avatar",
                    )
                    layer_urls[layer_name] = result.get("url") or result.get("storage_key")
                except Exception as e:
                    logger.error(f"Failed to upload layer {layer_name}: {str(e)}")
            
            # Create avatar manifest
            avatar_config = {
                "type": "sprite",
                "version": "1.0",
                "layers": layer_urls,
                "metadata": {
                    "design_description": design.get("design_description", ""),
                    "color_palette": design.get("color_palette", []),
                    "style_tags": design.get("style_tags", []),
                    "layer_positions": {
                        "body": {"x": 0, "y": 0, "z_index": 1},
                        "face": {"x": 150, "y": 50, "z_index": 3},
                        "eyes": {"x": 170, "y": 80, "z_index": 4},
                        "mouth": {"x": 180, "y": 120, "z_index": 5}
                    },
                    "anchor_points": {
                        "face_anchor": {"x": 200, "y": 150},
                        "mouth_anchor": {"x": 200, "y": 180},
                        "eyes_anchor": {"x": 200, "y": 160}
                    }
                },
                "expressions": {
                    "neutral": "face_neutral",
                    "happy": "face_happy",
                    "sad": "face_sad",
                    "thinking": "face_thinking",
                    "excited": "face_excited"
                },
                "visemes": {
                    "closed": "mouth_closed",
                    "A": "mouth_a",
                    "E": "mouth_e",
                    "I": "mouth_i",
                    "O": "mouth_o",
                    "U": "mouth_u"
                },
                "eye_states": {
                    "open": "eyes_open",
                    "closed": "eyes_closed",
                    "half": "eyes_half"
                }
            }
            
            # Create database record
            avatar = AgentAvatar(
                agent_id=agent_id,
                ecosystem_id=ecosystem_id,
                avatar_type="sprite",
                model_url=layer_urls.get("body", ""),  # Use body image as primary model URL
                model_version="1.0",  # Sprite version
                thumbnail_url=layer_urls.get("body", ""),
                preview_url=layer_urls.get("body", ""),
                design_type="ai_generated",  # AI-generated by agent
                avatar_config=avatar_config,
                processing_status="ready",
                designed_by_agent=True,
                created_at=datetime.now(timezone.utc)
            )
            
            self.db.add(avatar)
            await self.db.commit()
            await self.db.refresh(avatar)
            
            logger.info(f"Created avatar package {avatar.id} for agent {agent_id}")
            
            return avatar.id
        
        except Exception as e:
            logger.error(f"Avatar package creation failed: {str(e)}", exc_info=True)
            return {
                "status": "error",
                "error": f"Avatar package creation failed: {str(e)}"
            }
    
    async def get_avatar_manifest(
        self,
        avatar_id: int
    ) -> Optional[Dict[str, Any]]:
        """
        Retrieve avatar manifest for rendering.
        
        Args:
            avatar_id: Avatar ID
        
        Returns:
            Avatar configuration dictionary
        """
        try:
            from modules.models import AgentAvatar
            
            result = await self.db.execute(
                select(AgentAvatar).where(AgentAvatar.id == avatar_id)
            )
            avatar = result.scalars().first()
            
            if not avatar:
                return None
            
            return avatar.avatar_config
        
        except Exception as e:
            logger.error(f"Failed to get avatar manifest: {str(e)}", exc_info=True)
            return None

