#!/usr/bin/env python3
"""Compare vector provider configuration between ecosystems"""
from modules.database import SessionLocal
from modules.models import EcosystemVectorProvider, EcosystemVectorCollection
import json

db = SessionLocal()
try:
    print("Vector Provider Configuration Comparison")
    print("=" * 100)
    
    for eco_id in [1, 5]:
        print(f"\nEcosystem {eco_id}:")
        
        # Vector Provider
        provider = db.query(EcosystemVectorProvider).filter(
            EcosystemVectorProvider.ecosystem_id == eco_id
        ).first()
        
        if provider:
            print(f"  Provider: {provider.provider_name}")
            print(f"  Embedding Model: {provider.embedding_model}")
            print(f"  Connection Config: {json.dumps(provider.connection_config, indent=4)}")
        else:
            print(f"  NO VECTOR PROVIDER")
        
        # Vector Collections
        collections = db.query(EcosystemVectorCollection).filter(
            EcosystemVectorCollection.ecosystem_id == eco_id
        ).all()
        
        print(f"  Collections: {len(collections)}")
        for col in collections:
            print(f"    - {col.collection_name} (dimension: {col.embedding_dimension})")
            
finally:
    db.close()

