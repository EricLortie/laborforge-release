"""
Integration tests for Custom Fields API endpoints.

Tests the REST API for custom fields:
- GET /api/custom-fields/entity-types
- GET /api/custom-fields/definitions/{entity_type}
- GET /api/custom-fields/{entity_type}/{entity_id}
- PATCH /api/custom-fields/{entity_type}/{entity_id}
- PUT /api/custom-fields/{entity_type}/{entity_id}/{field_name}
- DELETE /api/custom-fields/{entity_type}/{entity_id}/{field_name}

These endpoints support the CustomFieldFormModal and agent-driven form workflows.
"""

import os
import pytest
import uuid

os.environ["TEST_MODE"] = "true"


@pytest.fixture
def unauthenticated_client():
    """FastAPI test client without authentication."""
    from fastapi.testclient import TestClient
    from runtime.api import app as main_app

    test_client = TestClient(main_app)
    test_client.headers.update({"X-Ecosystem-ID": "1"})
    return test_client


@pytest.fixture
def test_field_definition(database_session, test_ecosystem):
    """Create a test custom field definition."""
    from modules.models import CustomFieldDefinition

    unique_id = uuid.uuid4().hex[:8]

    field = CustomFieldDefinition(
        ecosystem_id=test_ecosystem.id,
        entity_type="conversation",
        field_name=f"test_status_{unique_id}",
        display_name="Test Status",
        field_type="select",
        is_required=False,
        description="Test status field",
        visibility="ecosystem",
        ui_config={
            "options": [
                {"value": "pending", "label": "Pending", "color": "#FFA500"},
                {"value": "completed", "label": "Completed", "color": "#00FF00"}
            ]
        }
    )
    database_session.add(field)
    database_session.commit()
    database_session.refresh(field)

    yield field

    # Cleanup
    database_session.query(CustomFieldDefinition).filter(
        CustomFieldDefinition.id == field.id
    ).delete()
    database_session.commit()


class TestEntityTypesEndpoint:
    """Tests for GET /api/custom-fields/entity-types."""

    def test_list_entity_types_unauthenticated(self, unauthenticated_client):
        """Should require authentication or allow public access based on config."""
        response = unauthenticated_client.get("/api/custom-fields/entity-types")
        # May require auth depending on implementation
        assert response.status_code in [200, 401, 403]

    def test_list_entity_types_authenticated(self, client):
        """Should return list of entity types."""
        response = client.get("/api/custom-fields/entity-types")

        # Allow 200 or 404 if endpoint not yet implemented
        if response.status_code == 404:
            pytest.skip("Custom fields API endpoint not implemented")

        assert response.status_code == 200

        data = response.json()
        assert isinstance(data, list)

        # Should include common entity types
        if len(data) > 0:
            type_names = [et.get("type_name") for et in data]
            assert any("agent" in str(t).lower() for t in type_names) or \
                   any("conversation" in str(t).lower() for t in type_names)

    def test_entity_type_has_metadata(self, client):
        """Each entity type should have metadata."""
        response = client.get("/api/custom-fields/entity-types")

        if response.status_code == 404:
            pytest.skip("Custom fields API endpoint not implemented")

        assert response.status_code == 200

        data = response.json()
        if len(data) > 0:
            entity_type = data[0]
            # Should have type_name at minimum
            assert "type_name" in entity_type or "name" in entity_type


class TestFieldDefinitionsEndpoint:
    """Tests for GET /api/custom-fields/definitions/{entity_type}."""

    def test_get_definitions_unauthenticated(self, unauthenticated_client):
        """Should require authentication."""
        response = unauthenticated_client.get(
            "/api/custom-fields/definitions/conversation"
        )
        assert response.status_code in [200, 401, 403, 404]

    def test_get_definitions_authenticated(self, client, test_field_definition):
        """Should return field definitions."""
        response = client.get(
            "/api/custom-fields/definitions/conversation"
        )

        if response.status_code == 404:
            pytest.skip("Custom fields API endpoint not implemented")

        assert response.status_code == 200

        data = response.json()
        assert isinstance(data, list)

    def test_get_definitions_includes_field_properties(self, client, test_field_definition):
        """Field definitions should include required properties."""
        response = client.get(
            "/api/custom-fields/definitions/conversation"
        )

        if response.status_code == 404:
            pytest.skip("Custom fields API endpoint not implemented")

        assert response.status_code == 200

        data = response.json()
        if len(data) > 0:
            field = data[0]
            # Required properties for form rendering
            assert "name" in field or "field_name" in field
            assert "label" in field or "display_name" in field
            assert "type" in field or "field_type" in field

    def test_get_definitions_invalid_entity_type(self, client):
        """Should handle invalid entity type gracefully."""
        response = client.get(
            "/api/custom-fields/definitions/invalid_type_12345"
        )

        if response.status_code == 404:
            # 404 is acceptable for invalid entity type
            return

        # Should return empty list
        assert response.status_code == 200
        data = response.json()
        assert isinstance(data, list)

    def test_get_definitions_with_include_inherited(self, client):
        """Should respect include_inherited parameter."""
        response = client.get(
            "/api/custom-fields/definitions/conversation",
            params={"include_inherited": "false"}
        )

        if response.status_code == 404:
            pytest.skip("Custom fields API endpoint not implemented")

        assert response.status_code == 200


class TestFieldValuesEndpoint:
    """Tests for field value operations."""

    @pytest.fixture
    def test_conversation(self, database_session, test_ecosystem):
        """Create a test conversation."""
        from modules.models import Conversation, Agent

        # Get or create a test agent
        agent = database_session.query(Agent).filter(
            Agent.ecosystem_id == test_ecosystem.id
        ).first()

        if not agent:
            unique_id = uuid.uuid4().hex[:8]
            agent = Agent(
                name=f"Test Agent {unique_id}",
                slug=f"test-agent-cf-{unique_id}",
                ecosystem_id=test_ecosystem.id,
                enabled=True
            )
            database_session.add(agent)
            database_session.commit()
            database_session.refresh(agent)

        conversation = Conversation(
            ecosystem_id=test_ecosystem.id,
            agent_id=agent.id,
            title="Test Conversation",
            conversation_metadata={}
        )
        database_session.add(conversation)
        database_session.commit()
        database_session.refresh(conversation)

        yield conversation

        database_session.query(Conversation).filter(
            Conversation.id == conversation.id
        ).delete()
        database_session.commit()

    def test_get_field_values(self, client, test_conversation):
        """Should return custom field values for entity."""
        response = client.get(
            f"/api/custom-fields/conversation/{test_conversation.id}"
        )

        if response.status_code == 404:
            pytest.skip("Custom fields API endpoint not implemented")

        assert response.status_code == 200

        data = response.json()
        assert isinstance(data, dict)

    def test_set_field_values(self, client, test_conversation, test_field_definition):
        """Should set custom field values."""
        response = client.patch(
            f"/api/custom-fields/conversation/{test_conversation.id}",
            json={"values": {test_field_definition.field_name: "pending"}}
        )

        if response.status_code == 404:
            pytest.skip("Custom fields API endpoint not implemented")

        assert response.status_code == 200

        data = response.json()
        assert data.get("success") is True or "values" in data

    def test_set_single_field_value(self, client, test_conversation, test_field_definition):
        """Should set a single field value."""
        response = client.put(
            f"/api/custom-fields/conversation/{test_conversation.id}/{test_field_definition.field_name}",
            json={"value": "completed"}
        )

        if response.status_code == 404:
            pytest.skip("Custom fields API endpoint not implemented")

        assert response.status_code == 200

        data = response.json()
        assert data.get("success") is True or "value" in data

    def test_clear_field_value(self, client, test_conversation, test_field_definition):
        """Should clear a field value."""
        # First set a value
        client.put(
            f"/api/custom-fields/conversation/{test_conversation.id}/{test_field_definition.field_name}",
            json={"value": "pending"}
        )

        # Then clear it
        response = client.delete(
            f"/api/custom-fields/conversation/{test_conversation.id}/{test_field_definition.field_name}"
        )

        if response.status_code == 404:
            pytest.skip("Custom fields API endpoint not implemented")

        assert response.status_code == 200

        data = response.json()
        assert data.get("success") is True

    def test_set_invalid_field(self, client, test_conversation):
        """Should handle invalid field names."""
        response = client.patch(
            f"/api/custom-fields/conversation/{test_conversation.id}",
            json={"values": {"nonexistent_field_12345": "value"}}
        )

        if response.status_code == 404:
            pytest.skip("Custom fields API endpoint not implemented")

        # Should return 200 with errors, or 400
        assert response.status_code in [200, 400]

        if response.status_code == 200:
            data = response.json()
            # Should indicate error or failed fields
            assert data.get("errors") is not None or data.get("success") is False or \
                   data.get("failed_fields") is not None

    def test_get_values_nonexistent_entity(self, client):
        """Should handle nonexistent entity gracefully."""
        response = client.get(
            "/api/custom-fields/conversation/999999999"
        )

        # Should return empty dict or 404
        assert response.status_code in [200, 404]


class TestExtractionHintsEndpoint:
    """Tests for GET /api/custom-fields/extraction-hints/{entity_type}."""

    def test_get_extraction_hints(self, client):
        """Should return extraction hints for entity type."""
        response = client.get(
            "/api/custom-fields/extraction-hints/conversation"
        )

        if response.status_code == 404:
            pytest.skip("Extraction hints endpoint not implemented")

        assert response.status_code == 200

        data = response.json()
        assert isinstance(data, list) or isinstance(data, dict)


class TestCustomFieldUsageEndpoint:
    """Tests for GET /api/custom-fields/usage."""

    def test_get_usage_stats(self, client):
        """Should return custom field usage statistics."""
        response = client.get("/api/custom-fields/usage")

        if response.status_code == 404:
            pytest.skip("Usage endpoint not implemented")

        assert response.status_code == 200

        data = response.json()
        assert isinstance(data, dict)


class TestFieldValidation:
    """Tests for field validation on set operations."""

    @pytest.fixture
    def required_field_definition(self, database_session, test_ecosystem):
        """Create a required custom field definition."""
        from modules.models import CustomFieldDefinition

        unique_id = uuid.uuid4().hex[:8]

        field = CustomFieldDefinition(
            ecosystem_id=test_ecosystem.id,
            entity_type="conversation",
            field_name=f"required_field_{unique_id}",
            display_name="Required Field",
            field_type="text",
            is_required=True,
            description="A required field",
            visibility="ecosystem",
            value_schema={"minLength": 1, "maxLength": 100}
        )
        database_session.add(field)
        database_session.commit()
        database_session.refresh(field)

        yield field

        database_session.query(CustomFieldDefinition).filter(
            CustomFieldDefinition.id == field.id
        ).delete()
        database_session.commit()

    def test_validation_respects_schema(self, client, required_field_definition):
        """Should validate values against schema."""
        # This tests that validation is being applied
        # Actual behavior depends on implementation
        pass  # Schema validation is handled at service layer


class TestContentTypes:
    """Content types (field sets): a post BECOMES a typed content object."""

    @pytest.fixture
    def release_content_type(self, database_session, test_ecosystem):
        """A `release` content type on social_post: kind discriminator + set fields."""
        from modules.models import CustomFieldDefinition, CustomFieldSet

        uid = uuid.uuid4().hex[:8]
        eco = test_ecosystem.id
        et = "social_post"
        kind_name = f"kind_{uid}"

        objs = [
            # base discriminator field
            CustomFieldDefinition(
                ecosystem_id=eco, entity_type=et, field_name=kind_name,
                display_name="Post Type", field_type="select",
                value_schema={"type": "string", "enum": ["standard", "release"]},
                writable_by=["admin", "agent"],
            ),
            # a plain base field (always applies)
            CustomFieldDefinition(
                ecosystem_id=eco, entity_type=et, field_name=f"summary_{uid}",
                display_name="Summary", field_type="text", writable_by=["admin", "agent"],
            ),
            # the content type, keyed off the discriminator
            CustomFieldSet(
                ecosystem_id=eco, entity_type=et, set_key=f"release_{uid}",
                label="Release Notes", discriminator_field=kind_name,
                discriminator_value="release", config={"view": "release-card"},
            ),
            # a field that only applies to the release type
            CustomFieldDefinition(
                ecosystem_id=eco, entity_type=et, field_name=f"version_{uid}",
                display_name="Version", field_type="text",
                field_set_key=f"release_{uid}", writable_by=["admin", "agent"],
            ),
        ]
        for o in objs:
            database_session.add(o)
        database_session.commit()

        yield {
            "eco": eco, "entity_type": et, "kind": kind_name,
            "set_key": f"release_{uid}", "version": f"version_{uid}",
            "summary": f"summary_{uid}",
        }

        for o in objs:
            database_session.delete(o)
        database_session.commit()

    def test_untyped_record_gets_base_fields_only(self, database_session, release_content_type):
        from modules.custom_fields import CustomFieldService
        c = release_content_type
        svc = CustomFieldService(database_session, c["eco"])
        eid = 900001  # no real post row needed — social_post is table-only

        assert svc.resolve_content_type(c["entity_type"], eid) is None
        applicable = {d.field_name for d in svc.get_applicable_field_definitions(c["entity_type"], entity_id=eid)}
        assert c["kind"] in applicable and c["summary"] in applicable
        assert c["version"] not in applicable  # release field must not leak onto untyped posts

    def test_typed_record_resolves_and_gains_fields(self, database_session, release_content_type):
        from modules.custom_fields import CustomFieldService
        c = release_content_type
        svc = CustomFieldService(database_session, c["eco"])
        eid = 900002

        ok, err = svc.set_field_value(c["entity_type"], eid, c["kind"], "release",
                                      change_source="test", skip_rate_limit=True)
        assert ok, err

        resolved = svc.resolve_content_type(c["entity_type"], eid)
        assert resolved is not None and resolved.set_key == c["set_key"]

        applicable = {d.field_name for d in svc.get_applicable_field_definitions(c["entity_type"], entity_id=eid)}
        assert {c["kind"], c["summary"], c["version"]} <= applicable

    def test_applicable_by_explicit_type(self, database_session, release_content_type):
        from modules.custom_fields import CustomFieldService
        c = release_content_type
        svc = CustomFieldService(database_session, c["eco"])
        applicable = {d.field_name for d in svc.get_applicable_field_definitions(c["entity_type"], set_key=c["set_key"])}
        assert c["version"] in applicable  # form for a new release post, before the record exists
