"""
Tool Profile Generator

Programmatically generates tool profiles from discovered MCP tools,
merging with manual YAML overrides. This ensures tool profiles stay
in sync with actual available tools while allowing manual curation.

Generation logic:
1. Load manual overrides from tool_profiles.yaml (these take precedence)
2. Scan MCPDiscoveredTool table for all available tools
3. Infer tier from:
   - TIER1_TOOL_PATTERNS (code patterns) -> core
   - capability tags (content.summarize, memory.*, etc.) -> core/dynamic
   - default -> dynamic
4. Generate merged profiles

Usage:
    from modules.seed_tool_profiles_generator import generate_and_seed_tool_profiles

    # Generate profiles from discovered tools + manual overrides
    result = generate_and_seed_tool_profiles(db)
"""

import logging
import re
from typing import Dict, List, Any, Optional, Set
from sqlalchemy.orm import Session

from modules.models import MCPDiscoveredTool, ToolProfile
from modules.conversations.semantic_tool_selector import TIER1_TOOL_PATTERNS, CATEGORY_TIERS

logger = logging.getLogger(__name__)


# Capability tags that indicate core tier tools
CORE_CAPABILITY_PATTERNS = [
    r"memory\.",           # Memory-related capabilities
    r"content\.summarize", # Summarization capabilities
    r"search\.",           # Search capabilities
    r"context\.",          # Context/awareness capabilities
]

# Capability tags that indicate specialized tier (require explicit access)
SPECIALIZED_CAPABILITY_PATTERNS = [
    r"admin\.platform",    # Platform admin operations
    r"security\.",         # Security operations
    r"federation\.",       # Federation operations
    r"execution\.",        # Code execution
]


def load_manual_overrides() -> Dict[str, Dict[str, Any]]:
    """
    Load manual tool profile overrides from YAML.

    Returns:
        Dict mapping tool_name -> profile config
    """
    from modules.seed_tool_profiles import load_tool_profile_configs

    profiles = load_tool_profile_configs()
    return {p['tool_name']: p for p in profiles if 'tool_name' in p}


def infer_tier_from_name(tool_name: str) -> Optional[str]:
    """
    Infer tier from tool name using TIER1_TOOL_PATTERNS.

    Args:
        tool_name: Tool name to check

    Returns:
        'core' if matches pattern, None otherwise
    """
    patterns = [re.compile(p) for p in TIER1_TOOL_PATTERNS]

    for pattern in patterns:
        if pattern.search(tool_name):
            return 'core'

    return None


def infer_tier_from_capabilities(capabilities: List[str]) -> Optional[str]:
    """
    Infer tier from capability tags.

    Args:
        capabilities: List of capability tags

    Returns:
        'core', 'specialized', or None (default to dynamic)
    """
    if not capabilities:
        return None

    cap_string = ' '.join(capabilities)

    # Check for core patterns
    for pattern in CORE_CAPABILITY_PATTERNS:
        if re.search(pattern, cap_string):
            return 'core'

    # Check for specialized patterns
    for pattern in SPECIALIZED_CAPABILITY_PATTERNS:
        if re.search(pattern, cap_string):
            return 'specialized'

    return None


def infer_category_from_capabilities(capabilities: List[str]) -> Optional[str]:
    """
    Infer category from capability tags.

    Args:
        capabilities: List of capability tags

    Returns:
        Category string or None
    """
    if not capabilities:
        return None

    # Take the first capability's prefix as category
    for cap in capabilities:
        if '.' in cap:
            return cap.split('.')[0]

    return None


def generate_tool_profiles(db: Session) -> List[Dict[str, Any]]:
    """
    Generate tool profiles from discovered MCP tools.

    Args:
        db: Database session

    Returns:
        List of generated profile dicts
    """
    # Load manual overrides (these take precedence)
    manual_overrides = load_manual_overrides()
    manual_tool_names = set(manual_overrides.keys())

    logger.info(f"Loaded {len(manual_overrides)} manual tool profile overrides")

    # Get all discovered tools
    discovered_tools = db.query(MCPDiscoveredTool).filter(
        MCPDiscoveredTool.enabled == True
    ).all()

    logger.info(f"Found {len(discovered_tools)} discovered MCP tools")

    generated_profiles: List[Dict[str, Any]] = []
    seen_names: Set[str] = set()

    for tool in discovered_tools:
        tool_name = tool.tool_name

        # Skip if already seen (dedup across server instances)
        if tool_name in seen_names:
            continue
        seen_names.add(tool_name)

        # Use manual override if exists
        if tool_name in manual_tool_names:
            profile = manual_overrides[tool_name].copy()
            profile['source'] = 'manual'
            generated_profiles.append(profile)
            continue

        # Infer tier from name patterns first
        tier = infer_tier_from_name(tool_name)

        # If no name match, try capabilities
        capabilities = tool.capabilities or []
        if not tier:
            tier = infer_tier_from_capabilities(capabilities)

        # Default to dynamic
        if not tier:
            tier = 'dynamic'

        # Infer category
        category = infer_category_from_capabilities(capabilities)

        # Build profile
        profile = {
            'tool_name': tool_name,
            'tier': tier,
            'category': category,
            'avg_schema_tokens': 300,  # Default estimate
            'source': 'generated',
        }

        # Add description-based trigger keywords if available
        if tool.description:
            # Extract potential keywords from description
            # (Simple heuristic: first few significant words)
            words = tool.description.lower().split()[:5]
            keywords = [w for w in words if len(w) > 3 and w.isalpha()]
            if keywords:
                profile['trigger_keywords'] = keywords[:3]

        generated_profiles.append(profile)

    # Add any manual overrides that weren't in discovered tools
    for tool_name, override in manual_overrides.items():
        if tool_name not in seen_names:
            profile = override.copy()
            profile['source'] = 'manual_only'
            generated_profiles.append(profile)

    logger.info(
        f"Generated {len(generated_profiles)} tool profiles "
        f"({len(manual_overrides)} manual, {len(seen_names)} discovered)"
    )

    return generated_profiles


def generate_and_seed_tool_profiles(
    db: Session,
    ecosystem_id: Optional[int] = None,
    skip_existing: bool = True,
) -> Dict[str, int]:
    """
    Generate and seed tool profiles from discovered tools.

    Args:
        db: Database session
        ecosystem_id: Optional ecosystem ID (None for platform-wide)
        skip_existing: If True, skip tools that already have profiles

    Returns:
        Dict with counts: {'created': N, 'updated': M, 'skipped': K, 'generated': G}
    """
    profiles = generate_tool_profiles(db)

    created = 0
    updated = 0
    skipped = 0

    for profile_data in profiles:
        try:
            tool_name = profile_data.get('tool_name')
            if not tool_name:
                skipped += 1
                continue

            # Check for existing profile
            existing = db.query(ToolProfile).filter(
                ToolProfile.tool_name == tool_name,
                ToolProfile.ecosystem_id == ecosystem_id
            ).first()

            if existing:
                if skip_existing and profile_data.get('source') == 'generated':
                    # Don't overwrite existing with generated
                    skipped += 1
                    continue

                # Update existing profile
                existing.tier = profile_data.get('tier', 'dynamic')
                existing.category = profile_data.get('category')
                existing.avg_schema_tokens = profile_data.get('avg_schema_tokens', 300)
                existing.trigger_keywords = profile_data.get('trigger_keywords')
                updated += 1
            else:
                # Create new profile
                new_profile = ToolProfile(
                    tool_name=tool_name,
                    tier=profile_data.get('tier', 'dynamic'),
                    category=profile_data.get('category'),
                    avg_schema_tokens=profile_data.get('avg_schema_tokens', 300),
                    trigger_keywords=profile_data.get('trigger_keywords'),
                    ecosystem_id=ecosystem_id,
                )
                db.add(new_profile)
                created += 1

        except Exception as e:
            logger.error(f"Failed to seed tool profile {profile_data.get('tool_name')}: {e}")
            skipped += 1

    try:
        db.commit()
        logger.info(
            f"Tool profile generation complete: {created} created, "
            f"{updated} updated, {skipped} skipped"
        )
    except Exception as e:
        db.rollback()
        logger.error(f"Failed to commit tool profiles: {e}")
        return {'created': 0, 'updated': 0, 'skipped': len(profiles), 'error': str(e)}

    return {
        'created': created,
        'updated': updated,
        'skipped': skipped,
        'generated': len(profiles),
    }


def get_profile_coverage_report(db: Session) -> Dict[str, Any]:
    """
    Generate a report on tool profile coverage.

    Returns:
        Dict with coverage statistics
    """
    # Count discovered tools
    total_discovered = db.query(MCPDiscoveredTool).filter(
        MCPDiscoveredTool.enabled == True
    ).count()

    # Count unique tool names
    unique_tools = db.query(MCPDiscoveredTool.tool_name).filter(
        MCPDiscoveredTool.enabled == True
    ).distinct().count()

    # Count existing profiles
    total_profiles = db.query(ToolProfile).count()

    # Count by tier
    core_profiles = db.query(ToolProfile).filter(
        ToolProfile.tier == 'core'
    ).count()

    dynamic_profiles = db.query(ToolProfile).filter(
        ToolProfile.tier == 'dynamic'
    ).count()

    specialized_profiles = db.query(ToolProfile).filter(
        ToolProfile.tier == 'specialized'
    ).count()

    # Find tools without profiles
    profile_names = {p.tool_name for p in db.query(ToolProfile.tool_name).all()}
    discovered_names = {
        t.tool_name for t in
        db.query(MCPDiscoveredTool.tool_name).filter(
            MCPDiscoveredTool.enabled == True
        ).distinct().all()
    }

    missing_profiles = discovered_names - profile_names

    return {
        'total_discovered_tools': total_discovered,
        'unique_tool_names': unique_tools,
        'total_profiles': total_profiles,
        'core_tier': core_profiles,
        'dynamic_tier': dynamic_profiles,
        'specialized_tier': specialized_profiles,
        'tools_missing_profiles': len(missing_profiles),
        'coverage_percent': (
            (total_profiles / unique_tools * 100) if unique_tools > 0 else 0
        ),
        'missing_tool_names': list(missing_profiles)[:20],  # Sample
    }


if __name__ == "__main__":
    import sys
    logging.basicConfig(level=logging.INFO)

    from modules.database import SessionLocal
    db = SessionLocal()

    try:
        if len(sys.argv) > 1 and sys.argv[1] == '--report':
            # Just print coverage report
            report = get_profile_coverage_report(db)
            print("\n=== Tool Profile Coverage Report ===")
            print(f"Total discovered tools: {report['total_discovered_tools']}")
            print(f"Unique tool names: {report['unique_tool_names']}")
            print(f"Total profiles: {report['total_profiles']}")
            print(f"  Core tier: {report['core_tier']}")
            print(f"  Dynamic tier: {report['dynamic_tier']}")
            print(f"  Specialized tier: {report['specialized_tier']}")
            print(f"Coverage: {report['coverage_percent']:.1f}%")
            print(f"Missing profiles: {report['tools_missing_profiles']}")
            if report['missing_tool_names']:
                print(f"Sample missing: {report['missing_tool_names'][:10]}")
        else:
            # Generate and seed
            result = generate_and_seed_tool_profiles(db)
            print(f"Result: {result}")
    finally:
        db.close()
