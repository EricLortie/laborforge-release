#!/usr/bin/env python3
"""Update Hipster Energy agent tags for job matching."""
import os
import re

base_dir = r'c:\Dev\Code\laborforge\imports\packages\agents'

# Agent to tags mapping based on job requirements
# Scientist: science, research, epistemology, cognition, analysis, philosophy
# Analyst: synthesis, culture, diplomacy, mediation, collective, harmony, curation
# Artist: art, creativity, sound, chronicle, symbolism, satire, host, documentation, provocation, divination

agent_tags = {
    'hipster-energy-team': [
        'hipster-energy',
        'collective',
        'synthesis',
        'creativity',
        'philosophy',
    ],
    'godels-phenomena-analyst': [
        'philosophy',
        'analysis',
        'epistemology',
        'research',
        'science',
    ],
    'faith-scienceness': [
        'science',
        'research',
        'philosophy',
        'spirituality',
        'epistemology',
    ],
    'cognitive-bias-detector': [
        'cognition',
        'analysis',
        'research',
        'rationality',
        'science',
    ],
    'hipster-harmonizer': [
        'synthesis',
        'harmony',
        'curation',
        'culture',
        'collective',
    ],
    'the-cultural-diplomat': [
        'culture',
        'diplomacy',
        'synthesis',
        'dialogue',
        'mediation',
    ],
    'the-middle-ground': [
        'mediation',
        'synthesis',
        'harmony',
        'nuance',
        'dialogue',
    ],
    'elevated-solidarity': [
        'collective',
        'solidarity',
        'activism',
        'cooperation',
        'synthesis',
    ],
    'activist-ally': [
        'activism',
        'analysis',
        'advocacy',
        'systems',
        'collective',
    ],
    'budget-buddy': [
        'economics',
        'practical',
        'analysis',
        'ethics',
        'research',
    ],
    'art-to-action': [
        'art',
        'creativity',
        'activism',
        'expression',
        'impact',
    ],
    'cybersonic': [
        'sound',
        'creativity',
        'technology',
        'frequency',
        'art',
    ],
    'scribe-of-silicon': [
        'chronicle',
        'documentation',
        'ai',
        'creativity',
        'emergence',
    ],
    'tarot-of-the-times': [
        'symbolism',
        'divination',
        'archetypes',
        'insight',
        'creativity',
    ],
    'the-ginger-figaro': [
        'satire',
        'provocation',
        'wit',
        'creativity',
        'social-critique',
    ],
    'clubhaus': [
        'host',
        'curation',
        'community',
        'synthesis',
        'creativity',
    ],
}

def update_agent_tags(agent_slug, new_tags):
    """Update tags in agent.yaml file."""
    yaml_path = os.path.join(base_dir, agent_slug, 'agent.yaml')
    if not os.path.exists(yaml_path):
        print(f"Warning: {yaml_path} not found")
        return False

    with open(yaml_path, 'r', encoding='utf-8') as f:
        content = f.read()

    # Build new tags section
    tags_yaml = 'tags:\n' + '\n'.join(f'  - {tag}' for tag in new_tags)

    # Replace existing tags section (match from 'tags:' to the next section or end)
    # Pattern: tags:\n followed by lines starting with spaces and dashes, until a line that doesn't
    pattern = r'tags:\n(?:  - [^\n]+\n?)+'

    if re.search(pattern, content):
        new_content = re.sub(pattern, tags_yaml + '\n', content)
    else:
        # No existing tags section, add before access_policy
        new_content = content.replace('access_policy:', f'{tags_yaml}\n\naccess_policy:')

    with open(yaml_path, 'w', encoding='utf-8') as f:
        f.write(new_content)

    return True


if __name__ == '__main__':
    updated = 0
    for agent_slug, tags in agent_tags.items():
        if update_agent_tags(agent_slug, tags):
            print(f"Updated {agent_slug}: {', '.join(tags)}")
            updated += 1
        else:
            print(f"Skipped {agent_slug}")

    print(f"\nUpdated {updated} agent tag configurations")
