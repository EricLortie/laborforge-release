"""
Conversation Analysis Prompt Templates

Simple template registry for analysis task prompts.
Supports different analysis depths and customization.

Now uses cascading configuration system - templates can be overridden per ecosystem.
"""

import logging
from typing import Dict, Any, Optional

logger = logging.getLogger(__name__)


# Template registry (simple Python dict)
ANALYSIS_TEMPLATES: Dict[str, str] = {
    "standard": """Analyze the following conversation for quality, sentiment, and escalation needs.

**Conversation ID**: {conversation_id}
**Agent**: {agent_name}
**Ecosystem**: {ecosystem_name}
**Message Count**: {message_count}

**User Message**:
{user_message}

**Agent Response**:
{agent_message}

**Your Task**:
1. Analyze the interaction quality and sentiment
2. Identify any flags requiring action:
   - needs_human_review: User frustration, confusion, or dissatisfaction
   - agent_performance_issue: Agent gave poor response, wrong tools, errors
   - escalation_required: Safety concern, critical issue, immediate attention
   - positive_interaction: Excellent interaction, learning opportunity
3. Store analysis results in the conversation metadata
4. If flags are set:
   - IF needs_human_review OR escalation_required: Create task for Admin Agent
   - IF agent_performance_issue: Create task for Robopsychologist
   - IF positive_interaction: Save example to agent memory

**Expected Output Format**:
Return a structured analysis with:
- sentiment (overall_sentiment, confidence, user_sentiment, agent_sentiment)
- intent (primary_intent, confidence, intent_fulfilled)
- quality (response_quality, relevance, helpfulness, clarity, overall_quality)
- flags (needs_human_review, agent_performance_issue, escalation_required, positive_interaction)
- tool_usage (tools_used, tool_usage_appropriate, missing_tools, tool_errors)
- summary (brief summary of conversation)
- key_points (list of key points)
- recommendations (list of recommendations for improvement)
- follow_up_actions (specific actions to take)

Use your task creation and memory tools as needed.
""",
    
    "quick": """Quick analysis of this conversation:

**Conversation ID**: {conversation_id}
**Agent**: {agent_name}

**User**: {user_message}
**Agent**: {agent_message}

Provide:
1. Sentiment (positive/negative/neutral)
2. Quality score (0-10)
3. Any critical flags (needs_human_review, agent_performance_issue, escalation_required, positive_interaction)
4. Brief summary (1-2 sentences)

Keep it concise - this is a quick check.
""",
    
    "deep": """Comprehensive deep analysis of this conversation.

**Conversation Context**:
- Conversation ID: {conversation_id}
- Agent: {agent_name} (Ecosystem: {ecosystem_name})
- Message Count: {message_count}
- Previous Interactions: {previous_interaction_count}

**Full Conversation History**:
{full_conversation_history}

**Current Exchange**:
**User**: {user_message}
**Agent**: {agent_message}

**Deep Analysis Requirements**:

1. **Sentiment Analysis**:
   - Overall sentiment and confidence
   - User sentiment progression throughout conversation
   - Agent sentiment and tone consistency
   - Sentiment shifts and triggers

2. **Intent Analysis**:
   - Primary and secondary intents
   - Intent fulfillment assessment
   - Unmet needs or implicit requests
   - Intent evolution during conversation

3. **Quality Assessment**:
   - Response quality (accuracy, completeness, relevance)
   - Helpfulness and actionability
   - Clarity and communication effectiveness
   - Contextual appropriateness
   - Overall quality with detailed reasoning

4. **Tool Usage Analysis**:
   - Tools used and appropriateness
   - Missing tools that should have been used
   - Tool errors or misuse
   - Tool selection reasoning

5. **Escalation Flags**:
   - needs_human_review (with detailed reasoning)
   - agent_performance_issue (specific problems identified)
   - escalation_required (severity and urgency)
   - positive_interaction (what made it excellent)

6. **Comprehensive Summary**:
   - Detailed conversation summary
   - Key points and insights
   - Patterns or trends identified
   - Recommendations for agent improvement
   - Recommendations for system improvements

7. **Follow-Up Actions**:
   - Specific actions required
   - Priority and urgency
   - Responsible parties (Admin Agent, Robopsychologist, etc.)

**Output**:
Provide a comprehensive structured analysis with all fields populated.
Create tasks for any required follow-ups and save valuable insights to memory.
""",
    
    "performance_review": """Agent Performance Review

**Agent Under Review**: {agent_name}
**Conversation ID**: {conversation_id}
**Triggered By**: {trigger_reason}

**Conversation**:
**User**: {user_message}
**Agent**: {agent_message}

**Performance Review Focus**:
1. Did the agent use appropriate tools?
2. Was the response accurate and helpful?
3. Were there any errors or mistakes?
4. Could the agent have done better?
5. What specific improvements are needed?

**Action Items**:
- If performance issue found: Create task for Robopsychologist with details
- If excellent performance: Save as positive example to agent memory
- Provide specific, actionable feedback

**Output**:
Focus on agent_performance_issue flag and detailed performance_issue_reason.
Include specific recommendations for improvement.
""",
    
    "escalation_check": """Escalation Assessment

**Conversation ID**: {conversation_id}
**Agent**: {agent_name}
**Trigger**: {trigger_reason}

**User Message**: {user_message}
**Agent Response**: {agent_message}

**Escalation Criteria**:
1. Safety concerns or harmful content
2. Critical system issues or outages
3. User expressing extreme frustration or anger
4. Requests beyond agent capabilities
5. Regulatory or compliance issues
6. Urgent business-critical matters

**Assessment**:
- Does this require immediate human attention?
- What is the severity level (low/medium/high/critical)?
- Who should handle this (Admin Agent, human support, etc.)?
- What is the recommended response time?

**Action**:
If escalation_required:
- Create high-priority task for Admin Agent
- Include severity, urgency, and recommended actions
- Flag for immediate notification

**Output**:
Focus on escalation_required flag and detailed escalation_reason.
Include severity assessment and recommended response time.
"""
}


def get_analysis_prompt(
    template_name: str = "standard",
    conversation_id: int = 0,
    agent_name: str = "Unknown",
    ecosystem_name: str = "Unknown",
    ecosystem_id: Optional[int] = None,
    message_count: int = 0,
    user_message: str = "",
    agent_message: str = "",
    full_conversation_history: Optional[str] = None,
    previous_interaction_count: int = 0,
    trigger_reason: Optional[str] = None,
    **kwargs
) -> str:
    """
    Get analysis prompt from cascading configuration system (with hardcoded fallback).
    
    Args:
        template_name: Template to use ('standard', 'quick', 'deep', 'performance_review', 'escalation_check')
        conversation_id: Conversation ID
        agent_name: Agent name
        ecosystem_name: Ecosystem name
        ecosystem_id: Ecosystem ID for cascading config (if None, uses hardcoded fallback)
        message_count: Number of messages in conversation
        user_message: User's message (truncated if needed)
        agent_message: Agent's message (truncated if needed)
        full_conversation_history: Full conversation history (for deep analysis)
        previous_interaction_count: Number of previous interactions
        trigger_reason: Why analysis was triggered
        **kwargs: Additional template variables
    
    Returns:
        Formatted prompt string
    """
    # Truncate messages if too long (keep first 500 chars for context)
    user_message_truncated = user_message[:500] + ('...' if len(user_message) > 500 else '')
    agent_message_truncated = agent_message[:500] + ('...' if len(agent_message) > 500 else '')
    
    # Build template variables
    template_vars = {
        "conversation_id": conversation_id,
        "agent_name": agent_name,
        "ecosystem_name": ecosystem_name,
        "message_count": message_count,
        "user_message": user_message_truncated,
        "agent_message": agent_message_truncated,
        "full_conversation_history": full_conversation_history or "Not available",
        "previous_interaction_count": previous_interaction_count,
        "trigger_reason": trigger_reason or "Scheduled analysis",
        **kwargs
    }
    
    # Try to get template from cascading config if ecosystem_id provided
    if ecosystem_id:
        try:
            from modules.cascading_config import CascadingConfigManager
            from modules.database import SessionLocal
            
            db = SessionLocal()
            try:
                config_manager = CascadingConfigManager(db)
                template_key = f"analysis.{template_name}"
                template = config_manager.get_system_prompt_template(
                    template_key=template_key,
                    ecosystem_id=ecosystem_id,
                    **template_vars
                )
                if template:
                    return template
            finally:
                db.close()
        except Exception as e:
            logger.warning(f"Failed to get template from cascading config, using fallback: {e}")
    
    # Fallback to hardcoded template
    template = ANALYSIS_TEMPLATES.get(template_name)
    if not template:
        logger.warning(f"Template '{template_name}' not found, using 'standard'")
        template = ANALYSIS_TEMPLATES["standard"]
    
    try:
        return template.format(**template_vars)
    except KeyError as e:
        logger.error(f"Missing template variable: {e}")
        # Return template with available variables
        return template.format_map(template_vars)


def register_custom_template(name: str, template: str) -> None:
    """
    Register a custom analysis template.
    
    Args:
        name: Template name
        template: Template string with {variable} placeholders
    """
    ANALYSIS_TEMPLATES[name] = template
    logger.info(f"Registered custom analysis template: {name}")


def list_templates() -> list[str]:
    """List all available template names."""
    return list(ANALYSIS_TEMPLATES.keys())

