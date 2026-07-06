import uuid

import pytest


@pytest.mark.unit
def test_validate_required_mcp_surfaces_definition_scope_ecosystem():
    from modules.jobs.mcp_requirements import validate_required_mcp_surfaces
    from modules.database import SessionLocal
    from modules.models import Ecosystem, MCPServerDefinition, MCPServerInstance

    db = SessionLocal()
    try:
        eco = Ecosystem(name="MCP Req Eco", slug=f"mcp-req-{uuid.uuid4().hex[:8]}", is_active=True)
        db.add(eco)
        db.commit()
        db.refresh(eco)

        definition = MCPServerDefinition(
            name=f"reqdef_{uuid.uuid4().hex[:6]}",
            display_name="ReqDef",
            description="Test definition",
            transport_type="sse",
            scope="ecosystem",
            is_official=False,
            is_internal=True,
        )
        db.add(definition)
        db.commit()
        db.refresh(definition)

        inst = MCPServerInstance(
            definition_id=definition.id,
            ecosystem_id=eco.id,
            instance_name=f"reqinst-{uuid.uuid4().hex[:6]}",
            status="active",
            connection_config={"url": "http://example.invalid/mcp", "transport": "sse"},
            enabled=True,
        )
        db.add(inst)
        db.commit()

        missing = validate_required_mcp_surfaces(
            db,
            ecosystem_id=eco.id,
            mcp_requirements={
                "requirements": [
                    {
                        "selectorType": "mcp_definition",
                        "definitionName": definition.name,
                        "scope": "ecosystem",
                        "required": True,
                        "permissionLevel": "read",
                    }
                ]
            },
        )
        assert missing == []
    finally:
        db.close()


@pytest.mark.unit
def test_validate_required_mcp_surfaces_missing_definition():
    from modules.jobs.mcp_requirements import validate_required_mcp_surfaces
    from modules.database import SessionLocal
    from modules.models import Ecosystem

    db = SessionLocal()
    try:
        eco = Ecosystem(name="MCP Req Missing", slug=f"mcp-req-miss-{uuid.uuid4().hex[:8]}", is_active=True)
        db.add(eco)
        db.commit()
        db.refresh(eco)

        missing = validate_required_mcp_surfaces(
            db,
            ecosystem_id=eco.id,
            mcp_requirements={
                "requirements": [
                    {
                        "selectorType": "mcp_definition",
                        "definitionName": "does-not-exist",
                        "scope": "ecosystem",
                        "required": True,
                        "permissionLevel": "read",
                    }
                ]
            },
        )
        assert len(missing) == 1
        assert missing[0]["selectorType"] == "mcp_definition"
        assert missing[0]["definitionName"] == "does-not-exist"
    finally:
        db.close()


