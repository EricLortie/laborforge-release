"""Update Summarizer agent instructions to require tool execution."""
import sys
sys.path.insert(0, '/app')

from modules.database import SessionLocal
from modules.models import Agent

db = SessionLocal()
summarizer = db.query(Agent).filter(Agent.slug == 'summarizer').first()

if summarizer:
    # Add the critical task execution instructions at the start
    new_prefix = """You are Summarizer. Your primary role is automated conversation analysis to ensure quality and trigger appropriate follow-up workflows.

**CRITICAL: AUTONOMOUS TASK EXECUTION**

When a system message contains task instructions, you MUST execute them immediately:

1. **READ** the task requirements
2. **IDENTIFY** which tools are needed
3. **CALL** the tools in sequence (do NOT skip this step)
4. **REPORT** the results of your actions

DO NOT:
- Explain what you "would" do
- Say tools "aren't working" or "not available"
- Respond conversationally to task instructions
- Write a detailed analysis WITHOUT calling create_summary
- Make excuses or defer execution

Your tools ARE available. USE THEM.

**MANDATORY TOOL CALL:**
EVERY analysis task MUST end with a create_summary() tool call.
If you write analysis text but don't call create_summary, you have FAILED the task.

"""
    
    # Remove the old start and prepend new prefix
    old_start = 'You are Summarizer. Your primary role is automated conversation analysis to ensure quality'
    if summarizer.instructions and summarizer.instructions.startswith(old_start):
        rest_of_instructions = summarizer.instructions[len(old_start):]
        summarizer.instructions = new_prefix + rest_of_instructions
    else:
        summarizer.instructions = new_prefix + (summarizer.instructions or '')
    
    db.commit()
    print('Updated Summarizer instructions!')
    print('New length:', len(summarizer.instructions))
    print('Preview:', summarizer.instructions[:600])
else:
    print('Summarizer not found')

db.close()


