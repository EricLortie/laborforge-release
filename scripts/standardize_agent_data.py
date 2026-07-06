#!/usr/bin/env python3
"""
Standardize agent data to logical patterns for autonomous AI ecosystem.

Fixes:
1. Memory scope: Creative/philosophical agents should use 'all' (not 'session')
2. Remove generic capabilities (text_generation, reasoning, retrieval, embed)
3. Fix confidence values (standardize to 0.85 for non-system agents)
4. Add email to primary agents
5. Ensure logical consistency across all agents
"""

import re
import sys
from pathlib import Path

# Generic capabilities to remove
GENERIC_CAPABILITIES = {'text_generation', 'reasoning', 'retrieval', 'embed'}

# Primary agent email assignment is intentionally not hardcoded here.
# If email seeding is needed, it should come from YAML imports or admin UI configuration.
PRIMARY_AGENT_EMAILS = {}


def standardize_agent_data(file_path: Path) -> tuple[int, bool]:
    """
    Standardize agent data in YAML file.
    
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
        agent_name = None
        agent_slug = None
        is_primary_agent = False
        ecosystem_name = None
        has_email = False
        email_line_idx = -1
        memory_scope_line_idx = -1
        confidence_line_idx = -1
        capabilities_start_idx = -1
        capabilities_end_idx = -1
        in_capabilities_block = False
        
        while i < len(lines):
            line = lines[i]
            
            # Detect start of new agent entry
            if line.startswith('- name:'):
                # Process previous agent if needed
                if in_agent:
                    # Fixes would be applied during processing
                    pass
                
                # Reset for new agent
                in_agent = True
                agent_name = line.split(':', 1)[1].strip()
                agent_slug = None
                is_primary_agent = False
                ecosystem_name = None
                has_email = False
                email_line_idx = -1
                memory_scope_line_idx = -1
                confidence_line_idx = -1
                capabilities_start_idx = -1
                capabilities_end_idx = -1
                in_capabilities_block = False
                new_lines.append(line)
                i += 1
                continue
            
            # Detect ecosystem name
            if in_agent and re.match(r'^\s+ecosystem_name:\s*', line):
                ecosystem_name = line.split(':', 1)[1].strip()
                # Check if this is the primary agent (name matches ecosystem)
                if ecosystem_name and agent_name:
                    # Primary agent typically has same name as ecosystem or is first agent
                    ecosystem_slug = ecosystem_name.replace('-', ' ').title()
                    if agent_name.lower() == ecosystem_slug.lower() or agent_name.lower() == ecosystem_name.replace('-', ' ').lower():
                        is_primary_agent = True
                new_lines.append(line)
                i += 1
                continue
            
            # Detect slug
            if in_agent and re.match(r'^\s+slug:\s*', line):
                agent_slug = line.split(':', 1)[1].strip()
                new_lines.append(line)
                i += 1
                continue
            
            # Check for email
            if in_agent and re.match(r'^\s+email:\s*', line):
                has_email = True
                email_line_idx = len(new_lines)
                new_lines.append(line)
                i += 1
                continue
            
            # Check for memory_scope
            if in_agent and re.match(r'^\s+memory_scope:\s*', line):
                memory_scope_line_idx = len(new_lines)
                current_scope = line.split(':', 1)[1].strip()
                # Fix: Creative/philosophical agents should use 'all', not 'session'
                # System agents use 'session', but non-system creative agents should use 'all'
                if current_scope == 'session' and not is_primary_agent:
                    # Check if this is a creative/philosophical agent (not system agent)
                    # We'll check is_platform_agent later, but for now assume non-primary = creative
                    # Actually, we need to check is_platform_agent first
                    new_lines.append(line)  # Keep for now, will fix after we know is_platform_agent
                else:
                    new_lines.append(line)
                i += 1
                continue
            
            # Check for is_platform_agent
            if in_agent and re.match(r'^\s+is_platform_agent:\s*', line):
                is_system = line.split(':', 1)[1].strip().lower() == 'true'
                # If we already processed memory_scope and this is not a system agent, fix it
                if memory_scope_line_idx >= 0 and not is_system:
                    # Check if memory_scope was 'session' and should be 'all'
                    if new_lines[memory_scope_line_idx].split(':', 1)[1].strip() == 'session':
                        new_lines[memory_scope_line_idx] = re.sub(
                            r'^\s+memory_scope:\s*session$',
                            '  memory_scope: all',
                            new_lines[memory_scope_line_idx]
                        )
                        agents_modified += 1
                new_lines.append(line)
                i += 1
                continue
            
            # Check for confidence
            if in_agent and re.match(r'^\s+confidence:\s*', line):
                confidence_line_idx = len(new_lines)
                current_confidence = float(line.split(':', 1)[1].strip())
                # Fix: Standardize to 0.85 for non-system agents (unless already higher)
                if current_confidence < 0.85 and not is_primary_agent:
                    # We'll check is_platform_agent later
                    new_lines.append(line)
                else:
                    new_lines.append(line)
                i += 1
                continue
            
            # Check for capabilities block start
            if in_agent and re.match(r'^\s+capabilities:\s*$', line):
                capabilities_start_idx = len(new_lines)
                in_capabilities_block = True
                capabilities_items = []
                j = i + 1
                # Collect all capability items
                while j < len(lines):
                    next_line = lines[j]
                    if re.match(r'^\s+- ', next_line):
                        item = re.match(r'^\s+-\s+(.+)$', next_line).group(1).strip()
                        capabilities_items.append((j, item))
                        j += 1
                    elif re.match(r'^\s*$', next_line):
                        j += 1
                    else:
                        break
                capabilities_end_idx = j
                
                # Check if all items are generic
                all_generic = all(item in GENERIC_CAPABILITIES for _, item in capabilities_items)
                some_generic = any(item in GENERIC_CAPABILITIES for _, item in capabilities_items)
                
                if all_generic:
                    # Remove entire capabilities block
                    i = capabilities_end_idx
                    agents_modified += 1
                    continue
                elif some_generic:
                    # Remove only generic items, keep custom ones
                    # We'll handle this by not adding generic items
                    new_lines.append(line)
                    for line_idx, item in capabilities_items:
                        if item not in GENERIC_CAPABILITIES:
                            new_lines.append(lines[line_idx])
                    i = capabilities_end_idx
                    agents_modified += 1
                    continue
                else:
                    # All custom, keep as-is
                    new_lines.append(line)
                    i += 1
                    continue
            
            # End of agent entry detection (next agent or end of file)
            if in_agent and (line.startswith('- name:') or i == len(lines) - 1):
                # Apply fixes before moving to next agent
                
                # Fix 1: Add email to primary agent if missing
                if is_primary_agent and not has_email and ecosystem_name in PRIMARY_AGENT_EMAILS:
                    # Find insertion point (after slug, before persona)
                    insert_idx = len(new_lines)
                    for j in range(len(new_lines) - 1, -1, -1):
                        if new_lines[j].strip().startswith('slug:'):
                            insert_idx = j + 1
                            break
                    new_lines.insert(insert_idx, f'  email: {PRIMARY_AGENT_EMAILS[ecosystem_name]}')
                    agents_modified += 1
                
                # Fix 2: Fix confidence if needed (after we know is_platform_agent)
                if confidence_line_idx >= 0:
                    current_conf = float(new_lines[confidence_line_idx].split(':', 1)[1].strip())
                    if current_conf < 0.85:
                        # Check if this is a system agent (we should have seen it by now)
                        is_system = False
                        for j in range(confidence_line_idx, len(new_lines)):
                            if re.match(r'^\s+is_platform_agent:\s*true', new_lines[j]):
                                is_system = True
                                break
                        if not is_system:
                            new_lines[confidence_line_idx] = re.sub(
                                r'^\s+confidence:\s*[\d.]+$',
                                '  confidence: 0.85',
                                new_lines[confidence_line_idx]
                            )
                            agents_modified += 1
                
                # Reset for next agent
                if line.startswith('- name:'):
                    in_agent = False
                    # Don't append this line yet, it will be handled in next iteration
                    i += 1
                    continue
            
            new_lines.append(line)
            i += 1
        
        new_content = '\n'.join(new_lines)
        
        # Clean up any double blank lines
        new_content = re.sub(r'\n\n\n+', '\n\n', new_content)
        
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
    
    if not agents_yaml_files:
        print("No agents.yaml files found", file=sys.stderr)
        sys.exit(1)
    
    print("Standardizing agent data to logical patterns...\n")
    print("Fixes applied:")
    print("  1. Memory scope: Creative agents use 'all' (not 'session')")
    print("  2. Remove generic capabilities (text_generation, reasoning, retrieval, embed)")
    print("  3. Fix confidence: Standardize to 0.85 for non-system agents")
    print("  4. Add email to primary agents\n")
    
    total_modified = 0
    files_changed = 0
    
    for yaml_file in sorted(agents_yaml_files):
        modified, changed = standardize_agent_data(yaml_file)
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




























