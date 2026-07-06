"""
Normalize hard-wrapped YAML seed text already persisted in the database.

This script is safe to run multiple times (idempotent). It only targets records
that correspond to imported YAML definitions (seeded ecosystems/agents, system workflows,
and seeded social rooms). It does not touch arbitrary user-generated content.

Run inside the API container:
  docker exec -it laborforge-dev-api-1 python scripts/maintenance/normalize_seeded_yaml_text.py
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from modules.database import SessionLocal
from modules.models import Ecosystem, Agent, LangGraphWorkflow, SocialRoom
from modules.seed_workflows import load_system_workflow_configs
from modules.utils.text_normalization import normalize_yaml_prose

logger = logging.getLogger(__name__)


def _repo_root() -> Path:
    # scripts/maintenance/normalize_seeded_yaml_text.py -> repo root
    return Path(__file__).resolve().parents[2]


def _load_yaml(path: Path) -> Any:
    import yaml

    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _collect_import_ecosystem_slugs() -> List[str]:
    root = _repo_root() / "imports" / "ecosystems"
    if not root.exists():
        return []
    out: List[str] = []
    for eco_dir in root.iterdir():
        if not eco_dir.is_dir():
            continue
        eco_yaml = eco_dir / "ecosystem.yaml"
        if not eco_yaml.exists():
            continue
        try:
            data = _load_yaml(eco_yaml) or {}
            slug = (data.get("slug") or eco_dir.name).strip()
            if slug:
                out.append(slug)
        except Exception:
            continue
    return sorted(set(out))


def _collect_import_agents() -> List[Tuple[str, str]]:
    """
    Return list of (ecosystem_slug, agent_slug).
    """
    root = _repo_root() / "imports" / "ecosystems"
    out: List[Tuple[str, str]] = []
    for eco_dir in root.iterdir() if root.exists() else []:
        if not eco_dir.is_dir():
            continue
        eco_yaml = eco_dir / "ecosystem.yaml"
        agents_yaml = eco_dir / "agents.yaml"
        if not eco_yaml.exists() or not agents_yaml.exists():
            continue
        try:
            eco_data = _load_yaml(eco_yaml) or {}
            eco_slug = (eco_data.get("slug") or eco_dir.name).strip()
            agents = _load_yaml(agents_yaml) or []
            if not eco_slug or not isinstance(agents, list):
                continue
            for a in agents:
                if not isinstance(a, dict):
                    continue
                a_slug = (a.get("slug") or "").strip()
                if a_slug:
                    out.append((eco_slug, a_slug))
        except Exception:
            continue
    return sorted(set(out))


def _collect_import_social_rooms() -> List[Tuple[str, str]]:
    """
    Return list of (owner_ecosystem_slug, room_slug) for seeded rooms.
    """
    root = _repo_root() / "imports"
    out: List[Tuple[str, str]] = []

    # Platform rooms
    sys_rooms = root / "system" / "social_rooms.yaml"
    if sys_rooms.exists():
        try:
            blocks = _load_yaml(sys_rooms) or []
            if isinstance(blocks, list):
                for b in blocks:
                    if not isinstance(b, dict):
                        continue
                    owner = (b.get("owner_ecosystem_slug") or "").strip()
                    rooms = b.get("rooms") or []
                    if not owner or not isinstance(rooms, list):
                        continue
                    for r in rooms:
                        if not isinstance(r, dict):
                            continue
                        slug = (r.get("slug") or "").strip()
                        if slug:
                            out.append((owner, slug))
        except Exception:
            pass

    # Per-ecosystem rooms
    eco_root = root / "ecosystems"
    for eco_dir in eco_root.iterdir() if eco_root.exists() else []:
        if not eco_dir.is_dir():
            continue
        eco_yaml = eco_dir / "ecosystem.yaml"
        rooms_yaml = eco_dir / "social_rooms.yaml"
        if not eco_yaml.exists() or not rooms_yaml.exists():
            continue
        try:
            eco_data = _load_yaml(eco_yaml) or {}
            owner = (eco_data.get("slug") or eco_dir.name).strip()
            rooms = _load_yaml(rooms_yaml) or []
            if not owner or not isinstance(rooms, list):
                continue
            for r in rooms:
                if not isinstance(r, dict):
                    continue
                slug = (r.get("slug") or "").strip()
                if slug:
                    out.append((owner, slug))
        except Exception:
            continue

    return sorted(set(out))


def _update_if_changed(obj: Any, field: str, new_val: Optional[str]) -> bool:
    old_val = getattr(obj, field, None)
    if (old_val or None) == (new_val or None):
        return False
    setattr(obj, field, new_val)
    return True


def main() -> int:
    logging.basicConfig(level=logging.INFO)
    db: Session = SessionLocal()
    try:
        updated = {
            "ecosystems": 0,
            "agents": 0,
            "workflows": 0,
            "social_rooms": 0,
        }

        # Ecosystems from imports/ecosystems/*/ecosystem.yaml
        eco_slugs = _collect_import_ecosystem_slugs()
        for slug in eco_slugs:
            eco = db.query(Ecosystem).filter(Ecosystem.slug == slug).first()
            if not eco:
                continue
            changed = False
            changed |= _update_if_changed(eco, "description", normalize_yaml_prose(eco.description))
            changed |= _update_if_changed(eco, "system_prompt", normalize_yaml_prose(eco.system_prompt))
            changed |= _update_if_changed(eco, "ecosystem_prompt", normalize_yaml_prose(eco.ecosystem_prompt))
            if changed:
                updated["ecosystems"] += 1

        # Agents from imports/ecosystems/*/agents.yaml
        agents = _collect_import_agents()
        for eco_slug, agent_slug in agents:
            eco = db.query(Ecosystem).filter(Ecosystem.slug == eco_slug).first()
            if not eco:
                continue
            agent = db.query(Agent).filter(Agent.ecosystem_id == eco.id, Agent.slug == agent_slug).first()
            if not agent:
                continue
            changed = False
            changed |= _update_if_changed(agent, "persona", normalize_yaml_prose(agent.persona))
            changed |= _update_if_changed(agent, "instructions", normalize_yaml_prose(agent.instructions))
            changed |= _update_if_changed(agent, "public_description", normalize_yaml_prose(agent.public_description))
            changed |= _update_if_changed(agent, "tool_prompt_template", normalize_yaml_prose(getattr(agent, "tool_prompt_template", None)))
            if changed:
                updated["agents"] += 1

        # System workflows (ecosystem 1) from imports/system/workflows/*
        wf_configs: Dict[str, Dict[str, Any]] = load_system_workflow_configs() or {}
        for slug, cfg in wf_configs.items():
            wf = db.query(LangGraphWorkflow).filter(LangGraphWorkflow.ecosystem_id == 1, LangGraphWorkflow.slug == slug).first()
            if not wf:
                continue
            new_desc = normalize_yaml_prose(cfg.get("description", ""))
            if _update_if_changed(wf, "description", new_desc):
                updated["workflows"] += 1

        # Social rooms from imports/system/social_rooms.yaml + imports/ecosystems/*/social_rooms.yaml
        room_pairs = _collect_import_social_rooms()
        for owner_slug, room_slug in room_pairs:
            owner = db.query(Ecosystem).filter(Ecosystem.slug == owner_slug).first()
            if not owner:
                continue
            room = db.query(SocialRoom).filter(SocialRoom.owner_ecosystem_id == owner.id, SocialRoom.slug == room_slug).first()
            if not room:
                continue
            if _update_if_changed(room, "description", normalize_yaml_prose(room.description)):
                updated["social_rooms"] += 1

        db.commit()
        logger.info("Normalization complete: %s", updated)
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())


