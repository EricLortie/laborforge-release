#!/usr/bin/env python3
"""
Seed the conversation-analysis and document-summarization workflows.
"""
from modules.seed_workflows import seed_system_workflows
from modules.database import SessionLocal

def main():
    print("\n" + "="*60)
    print("SEEDING SUMMARY WORKFLOWS")
    print("="*60 + "\n")
    
    db = SessionLocal()
    try:
        result = seed_system_workflows(db)
        
        print(f"✅ Seeded: {result.get('seeded', 0)} workflows")
        print(f"⏭️  Skipped: {result.get('skipped', 0)} workflows")
        print(f"❌ Errors: {len(result.get('errors', []))}")
        
        if result.get('errors'):
            print("\nErrors:")
            for error in result['errors']:
                print(f"  - {error}")
        
        print("\n" + "="*60)
        print("WORKFLOW SEEDING COMPLETE")
        print("="*60 + "\n")
        
    finally:
        db.close()

if __name__ == "__main__":
    main()

