"""
Print a nicely formatted reset summary.

This script takes the reset result dictionary and prints a clean,
user-friendly summary of what was seeded.
"""

def print_reset_summary(result: dict):
    """Print a formatted summary of the reset results."""
    if not result.get('success'):
        print(f"\n[X] Reset failed: {result.get('error', 'Unknown error')}")
        return
    
    total_time = result.get('total_time_seconds', 0)
    
    print(f"\n[OK] Reset completed successfully!")
    print(f"Total time: {total_time:.1f} seconds")
    
    # Core entities
    print(f"Ecosystems created: {result.get('ecosystems_created', 0)}")
    print(f"Users created: {result.get('users_created', 0)}")
    print(f"Agents created: {result.get('agents_created', 0)}")

    # Jobs App Store (Job Stacks)
    jobs_seeded = result.get('jobs_seeded', 0)
    job_installs_seeded = result.get('job_installs_seeded', 0)
    job_assignments_created = result.get('job_assignments_created', 0)
    if jobs_seeded > 0 or job_installs_seeded > 0 or job_assignments_created > 0:
        print(f"Jobs seeded: {jobs_seeded}")
        if job_installs_seeded > 0:
            print(f"  - Job installs seeded: {job_installs_seeded}")
        if job_assignments_created > 0:
            print(f"  - Job assignments created: {job_assignments_created}")
    
    # Tasks
    scheduled_tasks = result.get('scheduled_tasks_created', 0)
    agent_tasks = result.get('agent_tasks_created', 0)
    print(f"Scheduled tasks created: {scheduled_tasks}")
    if agent_tasks > 0:
        # Note: agent tasks include both scheduled (recurring) and one-time tasks (e.g. bootstrap).
        agent_tasks_scheduled = result.get("agent_tasks_scheduled")
        agent_tasks_one_time = result.get("agent_tasks_one_time")
        print(f"Agent tasks total: {agent_tasks}")
        if isinstance(agent_tasks_scheduled, int):
            print(f"  - Scheduled agent tasks: {agent_tasks_scheduled}")
        if isinstance(agent_tasks_one_time, int):
            print(f"  - One-time agent tasks: {agent_tasks_one_time}")
    
    # Workflows
    workflows = result.get('workflows_seeded', 0)
    if workflows > 0:
        print(f"Workflows seeded: {workflows}")
    
    # Conversations
    conversations = result.get('total_conversations', 0)
    if conversations > 0:
        print(f"Conversations created: {conversations}")
    
    # Models (new!)
    models_seeded = result.get('models_seeded', 0)
    if models_seeded > 0:
        print(f"Models seeded: {models_seeded}")
        
        free_tier = result.get('free_tier_models', 0)
        function_calling = result.get('function_calling_models', 0)
        vision = result.get('vision_models', 0)
        
        if free_tier > 0:
            print(f"  - Free tier models: {free_tier}")
        if function_calling > 0:
            print(f"  - Function calling models: {function_calling}")
        if vision > 0:
            print(f"  - Vision models: {vision}")
    
    # Providers
    providers = result.get('providers_configured', {})
    if isinstance(providers, dict):
        total_providers = providers.get('total', 0)
        if total_providers > 0:
            print(f"Providers configured: {total_providers}")
            
            model_providers = providers.get('model_providers', 0)
            file_storage = providers.get('file_storage', 0)
            vector_storage = providers.get('vector_storage', 0)
            database_providers = providers.get('database_providers', 0)
            
            if model_providers > 0:
                print(f"  - Model Providers (API Keys): {model_providers}")
            if file_storage > 0:
                print(f"  - File Storage Providers: {file_storage}")
            if vector_storage > 0:
                print(f"  - Vector Storage Providers: {vector_storage}")
            if database_providers > 0:
                print(f"  - Database Providers: {database_providers}")
            
            secrets_providers = providers.get('secrets_providers', 0)
            if secrets_providers > 0:
                print(f"  - Secrets Providers: {secrets_providers}")
        
    # Test suites (separate from providers)
    test_suites = providers.get('test_suites', 0)
    if test_suites > 0:
        print(f"Test suites seeded: {test_suites}")
    elif isinstance(providers, int):
        print(f"Providers configured: {providers}")
    
    # Prompt templates
    prompt_templates = result.get('prompt_templates_seeded', 0)
    if prompt_templates > 0:
        print(f"Prompt templates seeded: {prompt_templates}")
    
    # MCP Statistics
    mcp_instances = result.get('mcp_instances', 0)
    mcp_tools = result.get('mcp_tools_discovered', 0)
    if mcp_instances > 0 or mcp_tools > 0:
        print(f"MCP Servers configured: {mcp_instances}")
        if mcp_tools > 0:
            print(f"  - MCP Tools discovered: {mcp_tools}")
    
    # ADP Statistics
    agents_with_capabilities = result.get('agents_with_capabilities', 0)
    if agents_with_capabilities > 0:
        print(f"ADP-enabled agents: {agents_with_capabilities}")
        print(f"  - Agents with capabilities for discovery")


if __name__ == "__main__":
    # Example usage
    example_result = {
        'success': True,
        'total_time_seconds': 481.4,
        'ecosystems_created': 5,
        'users_created': 2,
        'agents_created': 13,
        'scheduled_tasks_created': 17,
        'agent_tasks_created': 18,
        'workflows_seeded': 16,
        'total_conversations': 2,
        'models_seeded': 1231,
        'free_tier_models': 5,
        'function_calling_models': 487,
        'vision_models': 89,
        'mcp_instances': 1,
        'mcp_tools_discovered': 6,
        'agents_with_capabilities': 13,
        'providers_configured': {
            'total': 88,
            'model_providers': 31,
            'file_storage': 25,
            'vector_storage': 25,
            'database_providers': 6,
            'secrets_providers': 1,
            'test_suites': 8
        }
    }
    
    print_reset_summary(example_result)


