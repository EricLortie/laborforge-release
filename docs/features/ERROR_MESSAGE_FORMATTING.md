# Error Message Formatting

**Version**: 0.32.0  
**Date**: 2025-11-10  
**Status**: Implemented

## Overview

LLM provider errors are now formatted in a user-friendly way instead of being displayed as raw JSON or stack traces. The system detects error types and provides actionable guidance to users.

## Problem

Previously, when LLM providers returned errors (rate limits, authentication failures, etc.), the system would display the raw error message:

```
I encountered an error: litellm.RateLimitError: OpenrouterException - {"error":{"message":"Provider returned error","code":429,"metadata":{"raw":"openai/gpt-oss-20b:free is temporarily rate-limited upstream..."}}}.
```

This is poor UX:
- ❌ Technical jargon (JSON, error codes)
- ❌ No actionable guidance
- ❌ Scary/confusing for end users
- ❌ No visual distinction from normal messages

## Solution

### Backend: Error Formatting (Two Layers)

**Layer 1: Agent Node** (`modules/agents/unified_agent.py`)

When exceptions occur during agent execution, they're caught and formatted:

1. **Detects error types** using exception names and message content
2. **Formats user-friendly messages** with:
   - Clear emoji indicators (⚠️ 🔐 📏 ⏱️ 🔌 ❌)
   - Plain English descriptions
   - Actionable solutions
   - No technical jargon

3. **Adds error metadata** to `AIMessage`:
   ```python
   AIMessage(
       content=user_friendly_message,
       additional_kwargs={
           "error": True,
           "error_type": "RateLimitError",
           "raw_error": str(e)[:500]
       }
   )
   ```

**Layer 2: Streaming Executor** (`modules/conversations/graph_executor.py`)

If exceptions bubble up to the streaming layer (e.g., during message saving or graph completion), they're also formatted:

- Added `_format_streaming_error()` method
- Uses same formatting logic as agent node for consistency
- Ensures streaming error events are user-friendly
- Handles cases where agent node formatting doesn't complete

### Frontend: Error Styling (`frontend/src/pages/ConversationViewerPage.tsx`)

Error messages are detected and rendered with Material-UI `Alert` component:

- Visual distinction (red/orange background)
- Detects errors by:
  - `message.metadata.error` flag
  - Error emoji prefixes (⚠️ ❌ 🔐)
  - Keywords like "Rate Limit Reached" or "Error"

## Supported Error Types

| Error Type | Detection | User Message |
|------------|-----------|--------------|
| **Rate Limit** | `RateLimitError`, `429`, "rate limit" | ⚠️ Rate Limit Reached + Solutions (wait, paid model, own key, local) |
| **Authentication** | `AuthenticationError`, `401`, "Invalid API" | 🔐 Authentication Error + Check credentials |
| **Context Length** | "context length", "token limit" | 📏 Context Length Exceeded + Use shorter prompt or larger model |
| **Timeout** | "timeout", "timed out" | ⏱️ Request Timeout + Retry or use faster model |
| **Connection** | "connection", "network" | 🔌 Connection Error + Check internet |
| **Generic** | All other exceptions | ❌ Error + Truncated message + Contact support |

## Example Output

**Before**:
```
I encountered an error: litellm.RateLimitError: OpenrouterException - {"error":{"message":"Provider returned error","code":429,"metadata":{"raw":"openai/gpt-oss-20b:free is temporarily rate-limited upstream. Please retry shortly, or add your own key to accumulate your rate limits: https://openrouter.ai/settings/integrations","provider_name":"Chutes"}},"user_id":"user_2kmWmrqDtCYoiJr20zFkCTXu8j6"}. Please try again.
```

**After**:
```
⚠️ **Rate Limit Reached**

OpenRouter has temporarily rate-limited the free tier model. This happens when too many requests are made in a short time.

**Solutions:**
• Wait a few minutes and try again
• Switch to a paid model in Settings
• Add your own API key for higher limits
• Use a local model (Ollama) for unlimited requests
```

## Best Practices

### ✅ DO:
- Parse error messages to extract key information
- Provide actionable guidance ("Switch to X" not "Error occurred")
- Use plain language ("too many requests" not "429 status code")
- Add visual indicators (emojis, Alert styling)
- Log raw errors for debugging (preserved in `additional_kwargs`)

### ❌ DON'T:
- Dump raw JSON/stack traces to users
- Use technical jargon (exception names, status codes)
- Blame the user ("Your API key is wrong")
- Hide all error details (preserve for debugging)

## Future Enhancements

1. **Error Recovery Actions**: Add buttons for "Switch Model", "Retry", "View Settings"
2. **Provider-Specific Guidance**: Deep links to provider documentation
3. **Error Analytics**: Track which errors occur most frequently
4. **Retry Logic**: Automatic retry with exponential backoff for transient errors
5. **User Notifications**: Toast/snackbar for background task errors

## Related Files

- `modules/agents/unified_agent.py` - Agent node error formatting
- `modules/conversations/graph_executor.py` - Streaming error formatting
- `frontend/src/pages/ConversationViewerPage.tsx` - Error detection and styling  
- `frontend/src/components/StreamingChatHandler.tsx` - Error event handling
- `frontend/src/components/ChatWindow.tsx` - Error display (Alert component)

## Testing

1. **Rate Limit**: Use free tier OpenRouter model with many requests
2. **Auth Error**: Set invalid API key in Settings
3. **Timeout**: Use slow model with complex prompt
4. **Connection**: Disconnect network during request
5. **Context Length**: Send very long conversation history

## References

- [LiteLLM Error Handling](https://docs.litellm.ai/docs/exception_mapping)
- [OpenRouter Rate Limits](https://openrouter.ai/docs#limits)
- [Material-UI Alert](https://mui.com/material-ui/react-alert/)

---

## Update: Infrastructure Error Handling & Database Persistence (2025-11-11)

### New Issues Discovered

**Problem**: When infrastructure errors occurred (e.g., OpenRouter 502, provider unavailable), errors were:
- ❌ Not saved to the database as messages
- ❌ Message bubble appeared empty in chat
- ❌ Error only shown as dismissible snackbar notification
- ❌ No user-friendly formatting for infrastructure errors (502, "No infrastructure available")

### Solution Implemented

**1. Infrastructure Error Detection** (`graph_executor.py` lines 481-501)

Added specific handling for infrastructure/service unavailable errors:
```python
# Handle infrastructure/service unavailable errors (OpenRouter 502, provider down, etc.)
if ("502" in error_str or 
    "infrastructure" in error_str.lower() or 
    "service unavailable" in error_str.lower() or
    "provider returned error" in error_str.lower()):
    provider = "The AI provider"
    if "OpenRouter" in error_str or "openrouter" in error_str.lower():
        provider = "OpenRouter"
    elif "Chutes" in error_str:
        provider = "The Chutes provider (via OpenRouter)"
    
    return (
        f"🚧 Service Temporarily Unavailable\n\n"
        f"{provider}'s infrastructure is currently experiencing issues..."
        f"Solutions:\n"
        f"• Wait a few minutes and try again\n"
        f"• Switch to a different model in Settings (recommended)\n"
        f"• Try a more stable provider (e.g., Gemini, OpenAI, Anthropic)"
    )
```

**2. Database Persistence** (`graph_executor.py` lines 401-453)

Added logic to save error messages to the database:
```python
# Save error message to database so it appears in chat history
try:
    agent = agent if 'agent' in locals() else conversation.agent
    user = user if 'user' in locals() else None
    
    # Create AIMessage with error content
    error_ai_message = AIMessage(
        content=formatted_error,
        response_metadata={
            "error": True,
            "error_type": type(e).__name__,
            "original_error": str(e)
        }
    )
    
    # Save to database (including user message if it exists)
    if user_message:
        await self._save_conversation_messages(
            conversation=conversation,
            user_message=user_message,
            ai_message=error_ai_message,
            agent=agent,
            user=user,
            tool_usage_details=[],
            routed_agent=None
        )
    else:
        # No user message yet, just save the error as an agent message
        error_message = Message(
            conversation_id=conversation.id,
            role="assistant",
            sender="agent",
            content=formatted_error,
            message_metadata={"error": True, "error_type": type(e).__name__}
        )
        self.db.add(error_message)
        self.db.commit()
except Exception as save_error:
    logger.error(f"Failed to save error message to database: {save_error}")
    # Don't raise - we've already yielded the error to the user
```

### Result

Now when infrastructure errors occur:
- ✅ Error message appears **in the chat history** (not just as snackbar)
- ✅ User-friendly formatting: "🚧 Service Temporarily Unavailable"
- ✅ Actionable solutions: Switch model, wait, try different provider
- ✅ Error is **persisted to database** for conversation continuity
- ✅ Specific handling for OpenRouter/Chutes provider issues
- ✅ Message bubble is **never empty** - always shows formatted error

### Example Output

**User**: "What's the weather in Halifax?"  
**Admin Agent** (when OpenRouter Chutes is down):
```
🚧 Service Temporarily Unavailable

The Chutes provider (via OpenRouter)'s infrastructure is currently experiencing issues or is unavailable to serve your request. This is typically a temporary issue.

Solutions:
• Wait a few minutes and try again
• Switch to a different model in Settings (recommended)
• Try a more stable provider (e.g., Gemini, OpenAI, Anthropic)

If using a free-tier model, consider upgrading to a paid model for better reliability.
```

---

**Last Updated**: 2025-11-11  
**Author**: AI Agent (Infrastructure error handling + database persistence)

