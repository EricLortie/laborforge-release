# modules/seed_ecosystems.py

from pathlib import Path
from modules.database import SessionLocal, Base, engine, get_db
from modules.models import Ecosystem, Agent, User, UserEcosystemMembership
from slugify import slugify
from modules.yaml_seeder import YAMLSeeder

def seed_ecosystems_and_agents():
    """
    Seed ecosystems and their agents from YAML imports.
    Ecosystems are processed in the following order:
    1. admin (system agents)
    2. brand (main brand - renamed from laborforge)
    3. social (social channels - renamed from the-lofts)
    """
    print(" Starting ecosystem and agent seeding process...")

    # Define the expected ecosystem order for launch
    expected_ecosystem_order = [
        "admin",
        "brand",
        "social",
        "public"
    ]
    
    print(f" Expected ecosystem order: {expected_ecosystem_order}")
    
    # Use YAML-based seeding from packages/platform
    print(" Using YAML-based seeding system...")
    yaml_seeder = YAMLSeeder(config_dir=Path("imports/packages/platform"))
    
    try:
        # Seed all data from YAML files
        results = yaml_seeder.seed_all()
        
        if "error" in results:
            print(f" YAML seeding failed: {results['error']}")
            if "details" in results:
                for detail in results["details"]:
                    print(f"   - {detail}")
            return results
        
        print(f" YAML Seeding Results:")
        print(f"  - Ecosystems: {len(results['ecosystems'])}")
        print(f"  - Users: {len(results['users'])}")
        print(f"  - Agents: {len(results['agents'])}")
        print(f"  - Tool Configs: {len(results['tool_configs'])}")
        print(f"  - System Tools: {len(results['system_tools'])}")
        
        # Show detailed ecosystem results
        for ecosystem_result in results['ecosystems']:
            if 'status' in ecosystem_result:
                status = "SUCCESS" if ecosystem_result['status'] == 'created' else "INFO"
                print(f"  {status} {ecosystem_result.get('name', 'Unknown')}: {ecosystem_result['status']}")
        
        # Verify all expected ecosystems exist
        db = SessionLocal()
        existing_ecosystems = {e.slug: e for e in db.query(Ecosystem).all()}
        db.close()
        
        missing_ecosystems = []
        for expected_slug in expected_ecosystem_order:
            if expected_slug not in existing_ecosystems:
                missing_ecosystems.append(expected_slug)
        
        if missing_ecosystems:
            print(f"  Warning: Missing expected ecosystems: {missing_ecosystems}")
            print("   This may indicate missing YAML import folders or import errors.")
            print("   The seeding will continue with available ecosystems.")
        else:
            print(f" All expected ecosystems are present: {list(existing_ecosystems.keys())}")
        
        print(" YAML-based seeding completed successfully!")
        return results
        
    except Exception as e:
        print(f" Error during YAML seeding: {e}")
        import traceback
        traceback.print_exc()
        return {"error": str(e)}

if __name__ == "__main__":
    seed_ecosystems_and_agents() 