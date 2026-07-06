"""
Analyze models.py and categorize models into System DB vs Ecosystem DB.

This script:
1. Parses models.py to extract all model classes
2. Analyzes their relationships and foreign keys
3. Categorizes them into system-wide vs ecosystem-specific
4. Generates a report for review before splitting
"""

import re
from pathlib import Path
from typing import Dict, List, Set, Tuple


def extract_models(file_path: str) -> Dict[str, Dict]:
    """Extract all model classes and their metadata."""
    with open(file_path, 'r', encoding='utf-8') as f:
        content = f.read()
    
    models = {}
    
    # Find all class definitions that inherit from Base
    class_pattern = r'class\s+(\w+)\(Base\):\s*\n\s*"""?(.*?)"""?\s*\n\s*__tablename__\s*=\s*"(\w+)"'
    
    for match in re.finditer(class_pattern, content, re.DOTALL):
        class_name = match.group(1)
        docstring = match.group(2).strip() if match.group(2) else ""
        table_name = match.group(3)
        
        # Find the class body (up to next class or end of file)
        class_start = match.end()
        next_class = re.search(r'\nclass\s+\w+\(Base\):', content[class_start:])
        class_end = class_start + next_class.start() if next_class else len(content)
        class_body = content[class_start:class_end]
        
        # Extract foreign keys
        fk_pattern = r'ForeignKey\(["\'](\w+)\.(\w+)["\']\)'
        foreign_keys = []
        for fk_match in re.finditer(fk_pattern, class_body):
            foreign_keys.append({
                'table': fk_match.group(1),
                'column': fk_match.group(2)
            })
        
        # Extract relationships
        rel_pattern = r'relationship\(["\'](\w+)["\'](.*?)\)'
        relationships = []
        for rel_match in re.finditer(rel_pattern, class_body):
            relationships.append(rel_match.group(1))
        
        # Check for ecosystem_id column
        has_ecosystem_id = 'ecosystem_id' in class_body
        
        models[class_name] = {
            'table_name': table_name,
            'docstring': docstring,
            'foreign_keys': foreign_keys,
            'relationships': relationships,
            'has_ecosystem_id': has_ecosystem_id,
            'line_start': content[:match.start()].count('\n') + 1
        }
    
    return models


def categorize_models(models: Dict[str, Dict]) -> Tuple[Set[str], Set[str], Dict[str, str]]:
    """
    Categorize models into System DB vs Ecosystem DB.
    
    Returns:
        (system_models, ecosystem_models, reasoning)
    """
    system_models = set()
    ecosystem_models = set()
    reasoning = {}
    
    # Define clear system-wide models
    SYSTEM_MODELS = {
        'User': 'User accounts are system-wide, shared across all ecosystems',
        'UserSession': 'User sessions are system-wide for authentication',
        'Ecosystem': 'Ecosystem metadata (not full data) stored in system DB',
        'UserEcosystemMembership': 'User-ecosystem relationships are system-wide',
        'PendingInvite': 'Invitations are system-wide',
        'OAuth2Client': 'OAuth2 clients are system-wide',
        'OAuth2AuthorizationCode': 'OAuth2 codes are system-wide',
        'OAuth2Authorization': 'OAuth2 authorizations are system-wide',
        'OAuth2AccessToken': 'OAuth2 access tokens are system-wide',
        'OAuth2RefreshToken': 'OAuth2 refresh tokens are system-wide',
        'ProviderModel': 'Shared model catalog across all ecosystems',
        'DatabaseProvider': 'Database provider definitions (NEW)',
        'EcosystemDatabaseConfig': 'Per-ecosystem database config (NEW)',
        'DataResidencyPolicy': 'System-wide data residency policies (NEW)',
        'EcosystemDataResidencyConfig': 'Per-ecosystem data residency config (NEW)',
    }
    
    # Models that clearly belong to ecosystems
    ECOSYSTEM_MODELS = {
        'Agent': 'Agents belong to specific ecosystems',
        'Conversation': 'Conversations are ecosystem-specific',
        'Message': 'Messages belong to conversations in ecosystems',
        'Task': 'Tasks are ecosystem-specific',
        'LangGraphWorkflow': 'Workflows are ecosystem-specific',
        'WorkflowExecution': 'Workflow executions are ecosystem-specific',
        'WorkflowNodeExecution': 'Node executions are ecosystem-specific',
        'EcosystemDocument': 'Documents are ecosystem-specific',
        'EcosystemDocumentChunk': 'Document chunks are ecosystem-specific',
        'AgentMemory': 'Agent memories are ecosystem-specific',
        'Memory': 'Memories are ecosystem-specific',
        'FileRecord': 'Files are ecosystem-specific',
        'FileVersion': 'File versions are ecosystem-specific',
        'FileProcessingJob': 'File processing jobs are ecosystem-specific',
        'ConversationParticipant': 'Conversation participants are ecosystem-specific',
        'ConversationAnalytics': 'Conversation analytics are ecosystem-specific',
        'AgentAnalytics': 'Agent analytics are ecosystem-specific',
        'EcosystemAnalytics': 'Ecosystem analytics are ecosystem-specific',
        'EcosystemVectorProvider': 'Vector providers are ecosystem-specific',
        'EcosystemVectorCollection': 'Vector collections are ecosystem-specific',
        'FileStorageProvider': 'Storage providers are ecosystem-specific',
        'EmailProvider': 'Email providers are ecosystem-specific',
        'AgentToolConfig': 'Agent tool configs are ecosystem-specific',
        'EcosystemToolConfig': 'Ecosystem tool configs are ecosystem-specific',
        'ToolRegistry': 'Tool registry entries',
        'ToolUsageAnalytics': 'Tool usage analytics are ecosystem-specific',
    }
    
    # Categorize based on predefined lists
    for model_name in models.keys():
        if model_name in SYSTEM_MODELS:
            system_models.add(model_name)
            reasoning[model_name] = SYSTEM_MODELS[model_name]
        elif model_name in ECOSYSTEM_MODELS:
            ecosystem_models.add(model_name)
            reasoning[model_name] = ECOSYSTEM_MODELS[model_name]
        else:
            # Heuristic: if has ecosystem_id, likely ecosystem-specific
            if models[model_name]['has_ecosystem_id']:
                ecosystem_models.add(model_name)
                reasoning[model_name] = f"Has ecosystem_id column -> ecosystem-specific"
            else:
                # Default to ecosystem for safety (can be reviewed)
                ecosystem_models.add(model_name)
                reasoning[model_name] = f"[!] NEEDS REVIEW - Defaulting to ecosystem DB"
    
    return system_models, ecosystem_models, reasoning


def generate_report(models: Dict[str, Dict], system_models: Set[str], ecosystem_models: Set[str], reasoning: Dict[str, str]):
    """Generate a human-readable report."""
    print("=" * 80)
    print("MODEL CATEGORIZATION REPORT")
    print("=" * 80)
    print()
    
    print(f"Total Models: {len(models)}")
    print(f"System DB Models: {len(system_models)}")
    print(f"Ecosystem DB Models: {len(ecosystem_models)}")
    print()
    
    print("=" * 80)
    print("SYSTEM DATABASE MODELS (Shared across all ecosystems)")
    print("=" * 80)
    for model in sorted(system_models):
        if model in models:
            print(f"\n{model} ({models[model]['table_name']})")
            print(f"  Line: {models[model]['line_start']}")
            print(f"  Reason: {reasoning.get(model, 'N/A')}")
            if models[model]['foreign_keys']:
                fk_list = [f"{fk['table']}.{fk['column']}" for fk in models[model]['foreign_keys']]
                print(f"  Foreign Keys: {fk_list}")
    
    print()
    print("=" * 80)
    print("ECOSYSTEM DATABASE MODELS (Per-ecosystem isolation)")
    print("=" * 80)
    for model in sorted(ecosystem_models):
        if model in models:
            print(f"\n{model} ({models[model]['table_name']})")
            print(f"  Line: {models[model]['line_start']}")
            print(f"  Reason: {reasoning.get(model, 'N/A')}")
            if models[model]['has_ecosystem_id']:
                print(f"  [X] Has ecosystem_id")
            if models[model]['foreign_keys']:
                fk_list = [f"{fk['table']}.{fk['column']}" for fk in models[model]['foreign_keys']]
                print(f"  Foreign Keys: {fk_list}")
    
    print()
    print("=" * 80)
    print("CROSS-DATABASE RELATIONSHIPS TO HANDLE")
    print("=" * 80)
    print()
    print("These relationships cross the system/ecosystem boundary and need special handling:")
    print()
    
    for model in ecosystem_models:
        if model not in models:
            continue
        for fk in models[model]['foreign_keys']:
            # Find which model this FK points to
            target_model = None
            for m_name, m_data in models.items():
                if m_data['table_name'] == fk['table']:
                    target_model = m_name
                    break
            
            if target_model and target_model in system_models:
                print(f"  {model}.{fk['table']}_id -> {target_model} (SYSTEM)")
                print(f"    [!] Ecosystem model references system model")
                print()
    
    print()
    print("=" * 80)
    print("MODELS NEEDING REVIEW [!]")
    print("=" * 80)
    for model, reason in reasoning.items():
        if "NEEDS REVIEW" in reason:
            print(f"\n{model}")
            print(f"  {reason}")
            if model in models:
                print(f"  Line: {models[model]['line_start']}")
                print(f"  Has ecosystem_id: {models[model]['has_ecosystem_id']}")


def main():
    models_file = Path(__file__).parent.parent / "modules" / "models.py"
    
    print(f"Analyzing: {models_file}")
    print()
    
    models = extract_models(str(models_file))
    system_models, ecosystem_models, reasoning = categorize_models(models)
    
    generate_report(models, system_models, ecosystem_models, reasoning)
    
    print()
    print("=" * 80)
    print("NEXT STEPS")
    print("=" * 80)
    print("1. Review the categorization above")
    print("2. Verify cross-database relationships are acceptable")
    print("3. Check models marked with ⚠️ NEEDS REVIEW")
    print("4. Once approved, run the model splitting script")
    print()


if __name__ == "__main__":
    main()

