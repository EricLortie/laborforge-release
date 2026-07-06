#!/usr/bin/env python3
"""
Simple verification script for seeding results.
Run this after seeding to check the database state.
"""

import sys
import os
sys.path.append(os.path.join(os.path.dirname(__file__), '..'))

from modules.database import SessionLocal
from modules.models import Ecosystem, User, Agent, UserEcosystemMembership

def verify_ecosystems():
    """Verify ecosystems were created correctly."""
    print("=== ECOSYSTEM VERIFICATION ===")
    db = SessionLocal()
    try:
        ecosystems = db.query(Ecosystem).all()
        for eco in ecosystems:
            print(f"  ID {eco.id}: {eco.name} (slug: {eco.slug})")
            if eco.settings:
                print(f"    Settings: {list(eco.settings.keys())}")
            else:
                print(f"    Settings: None")
    finally:
        db.close()

def verify_user_memberships():
    """Verify user-ecosystem memberships."""
    print("\n=== USER-ECOSYSTEM MEMBERSHIPS ===")
    db = SessionLocal()
    try:
        memberships = db.query(UserEcosystemMembership).join(User).join(Ecosystem).all()
        for membership in memberships:
            print(f"  {membership.user.email} -> {membership.ecosystem.name} (role: {membership.role})")
    finally:
        db.close()

def verify_agents():
    """Verify agent-ecosystem associations."""
    print("\n=== AGENT VERIFICATION ===")
    db = SessionLocal()
    try:
        agents = db.query(Agent).join(Ecosystem, Agent.ecosystem_id == Ecosystem.id).order_by(Agent.id).all()
        for agent in agents:
            print(f"  ID {agent.id}: {agent.name} in {agent.ecosystem.name} (ecosystem_id: {agent.ecosystem_id})")
    finally:
        db.close()

def verify_admin_ecosystem():
    """Verify admin ecosystem specifically."""
    print("\n=== ADMIN ECOSYSTEM DETAILS ===")
    db = SessionLocal()
    try:
        admin_eco = db.query(Ecosystem).filter(Ecosystem.slug == 'admin').first()
        if admin_eco:
            print(f"  ID: {admin_eco.id}")
            print(f"  Name: {admin_eco.name}")
            if admin_eco.settings:
                print(f"  Settings keys: {list(admin_eco.settings.keys())}")
                if 'provider_configs' in admin_eco.settings:
                    print(f"  Provider configs: {list(admin_eco.settings['provider_configs'].keys())}")
                else:
                    print("  No provider_configs found")
            else:
                print("  No settings")
        else:
            print("  Admin ecosystem not found")
    finally:
        db.close()

if __name__ == "__main__":
    verify_ecosystems()
    verify_user_memberships()
    verify_agents()
    verify_admin_ecosystem() 