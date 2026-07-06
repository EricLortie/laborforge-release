#!/usr/bin/env python3
"""Update Summarizer agent to use gpt-4o instead of polaris-alpha"""
from modules.database import SessionLocal
from modules.models import Agent

db = SessionLocal()

try:
    agent = db.query(Agent).filter(Agent.slug == 'summarizer').first()
    
    if not agent:
        print('\nSummarizer agent not found!')
        exit(1)
    
    print(f'\n========================================')
    print(f'Updating Summarizer Agent')
    print(f'========================================\n')
    print(f'Current:')
    print(f'  Provider: {agent.provider}')
    print(f'  Model: {agent.model}')
    
    # Update to valid model
    agent.provider = 'openai'
    agent.model = 'gpt-4o'
    
    db.commit()
    db.refresh(agent)
    
    print(f'\nUpdated:')
    print(f'  Provider: {agent.provider}')
    print(f'  Model: {agent.model}')
    print(f'\nAgent updated successfully!')
    print(f'========================================\n')
    
finally:
    db.close()

