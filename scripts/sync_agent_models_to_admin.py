#!/usr/bin/env python3
"""
Sync all agent model/provider values to match admin agent defaults.

Admin agent uses ecosystem defaults:
- provider: "gemini"
- model: "gemini-2.5-flash-preview-09-2025"
"""

import re
import sys
from pathlib import Path

# Admin agent defaults (from ecosystem model_config.text_generation)
ADMIN_PROVIDER = "gemini"
ADMIN_MODEL = "gemini-2.5-flash-preview-09-2025"


def update_agent_model_provider(file_path: Path) -> tuple[int, bool]:
    """
    Update all agents in YAML file to use admin agent's model/provider.
    
    Returns:
        (number_of_agents_modified, file_was_changed)
    """
    try:
        content = file_path.read_text(encoding='utf-8')
        original_content = content
        lines = content.split('\n')
        new_lines = []
        i = 0
        agents_modified = 0
        in_agent = False
        agent_has_model = False
        agent_has_provider = False
        model_line_idx = -1
        provider_line_idx = -1
        
        while i < len(lines):
            line = lines[i]
            
            # Detect start of new agent entry
            if line.startswith('- name:'):
                # Save previous agent if needed
                if in_agent:
                    # If we modified this agent, we already updated it
                    pass
                in_agent = True
                agent_has_model = False
                agent_has_provider = False
                model_line_idx = -1
                provider_line_idx = -1
                new_lines.append(line)
                i += 1
                continue
            
            # Detect end of agent entry (next agent or end of file)
            if in_agent and (line.startswith('- name:') or (i == len(lines) - 1)):
                # Before moving to next agent, ensure current agent has model/provider
                if in_agent and (not agent_has_model or not agent_has_provider):
                    # Find where to insert (after persona/instructions, before tools)
                    # Look backwards for a good insertion point
                    insert_idx = len(new_lines)
                    for j in range(len(new_lines) - 1, -1, -1):
                        if new_lines[j].strip().startswith('instructions:'):
                            # Find end of instructions block
                            k = j + 1
                            while k < len(new_lines):
                                if re.match(r'^\S', new_lines[k]) and not new_lines[k].startswith(' '):
                                    insert_idx = k
                                    break
                                k += 1
                            break
                        elif new_lines[j].strip().startswith('persona:'):
                            # Find end of persona block
                            k = j + 1
                            while k < len(new_lines):
                                if re.match(r'^\S', new_lines[k]) and not new_lines[k].startswith(' '):
                                    insert_idx = k
                                    break
                                k += 1
                            break
                    
                    # Insert model and provider if missing
                    if not agent_has_model:
                        new_lines.insert(insert_idx, f'  model: {ADMIN_MODEL}')
                        insert_idx += 1
                        agents_modified += 1
                    if not agent_has_provider:
                        new_lines.insert(insert_idx, f'  provider: {ADMIN_PROVIDER}')
                        agents_modified += 1
                
                # Reset for next agent
                if line.startswith('- name:'):
                    in_agent = False
                    agent_has_model = False
                    agent_has_provider = False
                    model_line_idx = -1
                    provider_line_idx = -1
                    # Don't append this line yet, it will be handled in next iteration
                    i += 1
                    continue
            
            # Check for model/provider lines
            if in_agent:
                if re.match(r'^\s+model:\s*', line):
                    agent_has_model = True
                    model_line_idx = len(new_lines)
                    # Update to admin model
                    new_lines.append(re.sub(r'^\s+model:\s*.+$', f'  model: {ADMIN_MODEL}', line))
                    agents_modified += 1
                    i += 1
                    continue
                elif re.match(r'^\s+provider:\s*', line):
                    agent_has_provider = True
                    provider_line_idx = len(new_lines)
                    # Update to admin provider
                    new_lines.append(re.sub(r'^\s+provider:\s*.+$', f'  provider: {ADMIN_PROVIDER}', line))
                    agents_modified += 1
                    i += 1
                    continue
            
            new_lines.append(line)
            i += 1
        
        new_content = '\n'.join(new_lines)
        
        if new_content != original_content:
            file_path.write_text(new_content, encoding='utf-8')
            return agents_modified, True
        
        return 0, False
        
    except Exception as e:
        print(f"Error processing {file_path}: {e}", file=sys.stderr)
        import traceback
        traceback.print_exc()
        return 0, False


def main():
    """Process all agents.yaml files."""
    imports_dir = Path("imports/ecosystems")
    
    if not imports_dir.exists():
        print(f"Error: {imports_dir} not found", file=sys.stderr)
        sys.exit(1)
    
    agents_yaml_files = list(imports_dir.glob("*/agents.yaml"))
    
    # Exclude admin ecosystem (it already uses these defaults)
    agents_yaml_files = [f for f in agents_yaml_files if 'admin' not in str(f)]
    
    if not agents_yaml_files:
        print("No agents.yaml files found (excluding admin)", file=sys.stderr)
        sys.exit(1)
    
    print(f"Admin agent defaults: provider={ADMIN_PROVIDER}, model={ADMIN_MODEL}\n")
    print(f"Found {len(agents_yaml_files)} agents.yaml file(s) to update\n")
    
    total_modified = 0
    files_changed = 0
    
    for yaml_file in sorted(agents_yaml_files):
        modified, changed = update_agent_model_provider(yaml_file)
        total_modified += modified
        if changed:
            files_changed += 1
            rel_path = yaml_file.relative_to(imports_dir.parent)
            print(f"✓ {rel_path}: Updated {modified} agent(s)")
        else:
            rel_path = yaml_file.relative_to(imports_dir.parent)
            print(f"  {rel_path}: No changes needed")
    
    print(f"\nSummary: Updated {total_modified} agent(s) across {files_changed} file(s)")


if __name__ == "__main__":
    main()







































