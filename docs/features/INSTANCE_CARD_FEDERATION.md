## Instance Card Federation (v0)

### What this is
This feature introduces a minimal, expandable foundation for federation by adding a **public, signed “Instance Card”** for each platform installation.

The goal is to make it possible (later) for other installations, registries, or discovery tools to identify an installation, validate that metadata was produced by that installation, and locate key protocol endpoints (starting with ADP).

### What ships in v0
- **DB-backed instance identity** (generated during seeding and stored in admin ecosystem settings): rotates when the database is reset/reseeded.
- **Public Instance Card endpoint**: `GET /api/public/instance`
- **ADP linkage**: ADP responses attach `metadata.instance` and `metadata.instance_card_url` so downstream consumers can tie agent listings to the installation identity.

### What the Instance Card contains (high level)
The Instance Card is a JSON payload that includes:
- **instance_id**: the installation identifier
- **public_key**: the signing key for verification
- **signature_algorithm** + **signature**: signature of the canonical JSON payload
- **endpoints**: key URLs (currently `instance_card_url` and `adp_base`)
- **notes**: explicit constraints like identity rotation on reset

It contains **no secrets**.

### No network behavior by default
This v0 feature does **not**:
- register to any central service
- “phone home”
- attempt peer discovery

Those are future opt-in expansions.

### Implementation locations
- **Identity + signing**: `modules/services/platform_instance_service.py`
- **Public endpoint**: `modules/api/public.py` (`GET /api/public/instance`)
- **ADP metadata injection**: `modules/protocols/adp/server.py`
- **Seed integration**: `scripts/reset/seed_manager.py` (runs a seed script in the API container)


