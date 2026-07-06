#!/usr/bin/env python3
"""
Remove generic capabilities field from all agents.yaml files.

Removes capabilities blocks that only contain generic model capabilities:
- text_generation
- reasoning
- retrieval
- embed

Keeps custom capabilities (like admin agent's system_information, etc.)
"""

import re
import sys
from pathlib import Path

# Generic capabilities that should be removed
GENERIC_CAPABILITIES = {'text_generation', 'reasoning', 'retrieval', 'embed'}


def remove_capabilities_from_yaml(file_path: Path) -> tuple[int, bool]:
    """
    Remove generic capabilities block from YAML file.
    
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
        
        while i < len(lines):
            line = lines[i]
            
            # Check if this is a capabilities line
            if re.match(r'^\s+capabilities:\s*$', line):
                # Found capabilities line - collect all list items
                capabilities_indent = len(line) - len(line.lstrip())
                list_items = []
                j = i + 1
                
                # Collect all list items (lines starting with -)
                while j < len(lines):
                    next_line = lines[j]
                    # Check if it's a list item (starts with spaces then -)
                    if re.match(r'^\s+- ', next_line):
                        # Extract the capability name
                        item_match = re.match(r'^\s+-\s+(.+)$', next_line)
                        if item_match:
                            list_items.append(item_match.group(1).strip())
                        j += 1
                    # Check if it's an empty line (continue)
                    elif re.match(r'^\s*$', next_line):
                        j += 1
                    # Check if next line is at same or less indentation (end of capabilities block)
                    elif len(next_line) - len(next_line.lstrip()) <= capabilities_indent:
                        break
                    else:
                        # Unexpected line - might be part of capabilities block, skip it
                        j += 1
                
                # Check if all items are generic capabilities
                if list_items and all(item in GENERIC_CAPABILITIES for item in list_items):
                    # Remove the capabilities block (skip from i to j)
                    agents_modified += 1
                    i = j
                    continue
                else:
                    # Keep non-generic capabilities - add all lines as-is
                    for k in range(i, j):
                        new_lines.append(lines[k])
                    i = j
                    continue
            
            new_lines.append(line)
            i += 1
        
        new_content = '\n'.join(new_lines)
        
        # Clean up any double blank lines that might have been created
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
    
    print(f"Found {len(agents_yaml_files)} agents.yaml file(s)\n")
    
    total_modified = 0
    files_changed = 0
    
    for yaml_file in sorted(agents_yaml_files):
        modified, changed = remove_capabilities_from_yaml(yaml_file)
        total_modified += modified
        if changed:
            files_changed += 1
            # Use relative path from imports_dir for cleaner output
            rel_path = yaml_file.relative_to(imports_dir.parent)
            print(f"✓ {rel_path}: Removed capabilities from {modified} agent(s)")
        else:
            rel_path = yaml_file.relative_to(imports_dir.parent)
            print(f"  {rel_path}: No changes needed")
    
    print(f"\nSummary: Modified {total_modified} agent(s) across {files_changed} file(s)")


if __name__ == "__main__":
    main()

