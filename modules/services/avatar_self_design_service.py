"""
Avatar Self-Design Service

Implements the agent self-design capability where agents create their own visual appearance.
"""

import json
import re
from typing import Dict, Any, Optional
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, update

from modules.models import Agent, AgentAvatar, AvatarGenerationCost
from modules.database import get_db_session


class AvatarSelfDesignService:
    """
    Service for agent self-design capability.
    Allows agents to analyze themselves and generate their own avatar designs.
    """
    
    def __init__(self, db: AsyncSession):
        self.db = db
    
    async def execute_self_design(
        self,
        agent_id: int,
        ecosystem_id: int,
        user_id: Optional[int] = None,
        conversation_id: Optional[int] = None,
        approval_required: bool = False,
        style_preferences: Optional[list] = None
    ) -> Dict[str, Any]:
        """
        Execute agent self-design workflow.
        
        Args:
            agent_id: Agent to design avatar for
            ecosystem_id: Ecosystem context
            user_id: User requesting the design
            conversation_id: Optional conversation for context
            approval_required: Whether to wait for user approval
            style_preferences: Optional style hints (e.g., ['anime', 'professional'])
            
        Returns:
            Design result with avatar_id or pending approval status
        """
        # Step 1: Load agent
        agent = await self._load_agent(agent_id, ecosystem_id)
        if not agent:
            raise ValueError(f"Agent {agent_id} not found in ecosystem {ecosystem_id}")
        
        # Step 2: Agent analyzes itself and generates design
        design_result = await self._generate_design_with_agent(
            agent, 
            conversation_id,
            style_preferences
        )
        
        if approval_required:
            # Save design for approval (without generating yet)
            return {
                "status": "pending_approval",
                "design": design_result,
                "agent_id": agent_id,
                "message": "Design generated. Awaiting user approval."
            }
        
        # Step 3: Generate image from design prompt
        # Note: This would integrate with image generation providers (Stability AI, DALL-E)
        # For now, we create a placeholder
        image_url = await self._generate_avatar_image(
            design_result.get("generation_prompt", ""),
            design_result.get("style", "anime"),
            ecosystem_id
        )
        
        # Step 4: Convert image to Live2D model
        # Note: This would integrate with Live2D conversion service
        model_url = await self._convert_to_live2d(image_url, agent_id, ecosystem_id)
        
        # Step 5: Save avatar to database
        avatar = await self._save_avatar(
            agent_id=agent_id,
            ecosystem_id=ecosystem_id,
            model_url=model_url,
            design_result=design_result,
            designed_by_agent=True,
            created_by_user_id=user_id
        )
        
        return {
            "status": "completed",
            "avatar_id": avatar.id,
            "design": design_result,
            "model_url": model_url,
            "message": "Avatar generated successfully!"
        }
    
    async def _load_agent(self, agent_id: int, ecosystem_id: int) -> Optional[Agent]:
        """Load agent from database."""
        result = await self.db.execute(
            select(Agent).where(
                Agent.id == agent_id,
                Agent.ecosystem_id == ecosystem_id
            )
        )
        return result.scalar_one_or_none()
    
    def _get_design_prompt(self, agent: Agent, style_hint: str, ecosystem_id: int) -> str:
        """Get design prompt from cascading config with fallback."""
        try:
            from modules.cascading_config import CascadingConfigManager
            from modules.database import SessionLocal
            
            db = SessionLocal()
            try:
                config_manager = CascadingConfigManager(db)
                template = config_manager.get_system_prompt_template(
                    template_key="avatar.self_design",
                    ecosystem_id=ecosystem_id,
                    agent_name=agent.name,
                    agent_persona=agent.persona or "General AI assistant",
                    agent_role=agent.instructions or "Help users with various tasks",
                    agent_capabilities=', '.join(agent.capabilities or []),
                    style_hint=style_hint
                )
                if template:
                    return template
            finally:
                db.close()
        except Exception as e:
            import logging
            logging.getLogger(__name__).warning(f"Failed to get avatar prompt from config: {e}")
        
        # Fallback prompt
        return f"""Design your own visual appearance as an AI avatar.

Your Profile:
- Name: {agent.name}
- Persona: {agent.persona or "General AI assistant"}
- Role: {agent.instructions or "Help users with various tasks"}
- Capabilities: {', '.join(agent.capabilities or [])}

Create a visual description that reflects your personality and purpose.
Style preference: {style_hint}

Return ONLY valid JSON:
{{
  "design_description": "Detailed visual description (2-3 sentences)",
  "reasoning": "Why this design fits your role (1-2 sentences)",
  "generation_prompt": "Optimized prompt for AI image generation",
  "style": "{style_hint}",
  "color_palette": ["#hex1", "#hex2", "#hex3"]
}}"""
    
    async def _generate_design_with_agent(
        self,
        agent: Agent,
        conversation_id: Optional[int],
        style_preferences: Optional[list]
    ) -> Dict[str, Any]:
        """
        Use agent's own LLM to generate design.
        
        This method would integrate with the agent execution system to have
        the agent analyze its own persona and generate a visual description.
        """
        # Build self-design prompt using cascading config
        style_hint = ", ".join(style_preferences) if style_preferences else "anime"
        
        # Try to get prompt from cascading config
        prompt = self._get_design_prompt(
            agent=agent,
            style_hint=style_hint,
            ecosystem_id=agent.ecosystem_id
        )
        
        # For MVP: Generate a basic design based on agent properties
        # In production, this would call the actual agent execution system
        design = self._generate_basic_design(agent, style_hint)
        
        return design
    
    def _generate_basic_design(self, agent: Agent, style: str) -> Dict[str, Any]:
        """
        Generate a basic design based on agent properties.
        Placeholder for actual LLM-based generation.
        """
        # Extract key characteristics from agent
        is_technical = any(word in (agent.persona or "").lower() for word in ["technical", "support", "engineer", "developer"])
        is_creative = any(word in (agent.persona or "").lower() for word in ["creative", "artist", "designer", "writer"])
        is_professional = any(word in (agent.persona or "").lower() for word in ["professional", "business", "executive"])
        
        # Generate basic description
        if is_technical:
            description = f"A professional technical specialist with modern attire, possibly with glasses or tech accessories. {agent.name} appears knowledgeable and approachable, with a color scheme suggesting reliability."
            colors = ["#2196F3", "#1976D2", "#0D47A1"]  # Blue tones
        elif is_creative:
            description = f"A creative and expressive character with artistic flair. {agent.name} has a vibrant, approachable appearance with colors that inspire creativity."
            colors = ["#9C27B0", "#E91E63", "#FF9800"]  # Purple, pink, orange
        elif is_professional:
            description = f"A polished professional with business attire. {agent.name} conveys competence and trustworthiness with a conservative color palette."
            colors = ["#37474F", "#455A64", "#607D8B"]  # Gray/blue professional
        else:
            description = f"A friendly and approachable character. {agent.name} has a warm, welcoming appearance with balanced colors."
            colors = ["#4CAF50", "#8BC34A", "#CDDC39"]  # Green tones
        
        generation_prompt = f"Character portrait, {style} style, {description}, clean background, high quality, detailed, standing pose, friendly expression, well-lit"
        
        return {
            "design_description": description,
            "reasoning": f"I chose this design to reflect my role as {agent.persona or 'an AI assistant'}. The visual appearance aligns with my purpose of {agent.instructions[:100] if agent.instructions else 'helping users'}...",
            "generation_prompt": generation_prompt,
            "style": style,
            "color_palette": colors
        }
    
    async def _generate_avatar_image(
        self,
        prompt: str,
        style: str,
        ecosystem_id: int
    ) -> str:
        """
        Generate character image using AI via EntityImageService.

        Integrates with configured image generation providers:
        - Stability AI
        - DALL-E
        - OpenAI

        Args:
            prompt: Image generation prompt
            style: Style preference (e.g., 'anime', 'professional')
            ecosystem_id: Ecosystem context for provider config

        Returns:
            Generated image URL or placeholder if generation fails
        """
        from modules.database import SessionLocal
        from modules.services.entity_image_service import EntityImageService
        import logging

        logger = logging.getLogger(__name__)

        # EntityImageService uses sync sessions, so we create one
        sync_db = SessionLocal()
        try:
            service = EntityImageService(sync_db, ecosystem_id, max_retries=2)

            # Build enhanced prompt with style
            styled_prompt = f"{prompt}\n\nStyle: {style} style, character portrait, clean background, high quality"

            # Use the generic generate_image method with prompt override
            # We'll generate a temporary entity to get the image
            # In practice, we want the raw image bytes, but EntityImageService
            # handles the full pipeline (generate + upload + save)

            # For avatar generation, we use the _generate_with_retry method
            # which returns raw image bytes before upload
            gen_result = await service._generate_with_retry(
                prompt=styled_prompt,
                size="1024x1024",
                image_type="avatar",
                entity_type="agent",
                entity_id=0,  # Placeholder - actual entity updated later
            )

            if not gen_result:
                logger.warning(f"No image generation configured for ecosystem {ecosystem_id}")
                return f"placeholder://generated-avatar-{ecosystem_id}.png"

            if "error" in gen_result:
                logger.error(f"Image generation failed: {gen_result['error']}")
                return f"placeholder://generated-avatar-{ecosystem_id}.png"

            # Upload the generated image
            upload_result = await service._upload_image(
                image_bytes=gen_result["image_bytes"],
                entity_type="avatar",
                entity_id=ecosystem_id,
                image_type="avatar_self_design",
            )

            if upload_result.get("success") and upload_result.get("url"):
                logger.info(f"Avatar image generated and uploaded: {upload_result['url']}")
                return upload_result["url"]

            logger.warning(f"Upload failed: {upload_result.get('error', 'Unknown error')}")
            return f"placeholder://generated-avatar-{ecosystem_id}.png"

        except Exception as e:
            logger.error(f"Avatar image generation failed: {e}", exc_info=True)
            return f"placeholder://generated-avatar-{ecosystem_id}.png"
        finally:
            sync_db.close()
    
    async def _convert_to_live2d(
        self,
        image_url: str,
        agent_id: int,
        ecosystem_id: int
    ) -> str:
        """
        Convert static image to Live2D model.

        Full Live2D conversion requires:
        - Live2D Cubism SDK integration
        - Automated mesh generation and rigging
        - Parameter setup for expressions/physics
        - VTuber creation tools (e.g., VTube Studio compatible output)

        Current implementation: Returns the source image URL for use as a
        sprite-based avatar (avatar_type='sprite'). The AgentAvatar model
        stores this in model_url and can render it with CSS-based animations.

        Future implementation would:
        1. Segment face/body parts from the image
        2. Generate mesh topology for each part
        3. Set up deformation parameters
        4. Create physics chains for hair/clothing
        5. Output .model3.json + textures

        Args:
            image_url: Source character image URL
            agent_id: Agent ID for the avatar
            ecosystem_id: Ecosystem context

        Returns:
            URL to the avatar model (currently the source image for sprite use)
        """
        import logging
        logger = logging.getLogger(__name__)

        # Live2D conversion not yet implemented - use sprite mode
        # The image URL works as-is for sprite-based avatars
        if image_url.startswith("placeholder://"):
            logger.debug(f"Live2D conversion skipped - source is placeholder")
            return image_url

        # For real images, return the image URL - it can be used as sprite
        # The _save_avatar method will set avatar_type based on this
        logger.info(
            f"Live2D conversion not implemented - using sprite mode for agent {agent_id}"
        )
        return image_url
    
    async def _save_avatar(
        self,
        agent_id: int,
        ecosystem_id: int,
        model_url: str,
        design_result: Dict[str, Any],
        designed_by_agent: bool,
        created_by_user_id: Optional[int]
    ) -> AgentAvatar:
        """Save avatar to database."""
        # Deactivate current avatar if exists
        await self.db.execute(
            update(AgentAvatar)
            .where(
                AgentAvatar.agent_id == agent_id,
                AgentAvatar.is_active == True
            )
            .values(is_active=False)
        )
        
        # Create new avatar
        avatar = AgentAvatar(
            agent_id=agent_id,
            ecosystem_id=ecosystem_id,
            model_url=model_url,
            design_type='ai_generated',
            designed_by_agent=designed_by_agent,
            generation_provider='stability_ai',  # Default, would be configurable
            generation_prompt=design_result.get('generation_prompt'),
            generation_config=design_result,
            avatar_config={
                'expressions': self._generate_default_expressions(),
                'lip_sync': self._generate_default_lip_sync(),
                'idle_animation': {
                    'enabled': True,
                    'blink_interval_ms': 3000,
                    'breathing_speed': 1.0
                },
                'position': {
                    'x': 0,
                    'y': 0,
                    'scale': 1.0
                }
            },
            is_active=True,
            processing_status='ready',
            created_by_user_id=created_by_user_id
        )
        
        self.db.add(avatar)
        await self.db.commit()
        await self.db.refresh(avatar)
        
        return avatar
    
    def _generate_default_expressions(self) -> Dict[str, str]:
        """Generate default expression mappings."""
        return {
            "neutral": "exp_neutral",
            "happy": "exp_smile",
            "sad": "exp_sad",
            "angry": "exp_angry",
            "surprised": "exp_surprised",
            "thinking": "exp_thinking"
        }
    
    def _generate_default_lip_sync(self) -> Dict[str, Any]:
        """Generate default lip-sync configuration."""
        return {
            "enabled": True,
            "viseme_mapping": {
                "A": "mouth_a",
                "E": "mouth_e",
                "I": "mouth_i",
                "O": "mouth_o",
                "U": "mouth_u"
            },
            "smoothing": 0.3
        }

