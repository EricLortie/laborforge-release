import uuid

from fastapi.testclient import TestClient

from modules.database import SessionLocal
from modules.models import Agent, Ecosystem, OAuth2Client, User, UserEcosystemMembership
from runtime.api import app


def _create_member_with_two_ecosystems() -> tuple[int, int, int, str]:
    from modules.api.auth import pwd_context

    db = SessionLocal()
    try:
        eco_a = Ecosystem(
            name="Authz Harden A",
            slug=f"authz-a-{uuid.uuid4().hex[:8]}",
            is_active=True,
        )
        eco_b = Ecosystem(
            name="Authz Harden B",
            slug=f"authz-b-{uuid.uuid4().hex[:8]}",
            is_active=True,
        )
        db.add_all([eco_a, eco_b])
        db.commit()
        db.refresh(eco_a)
        db.refresh(eco_b)

        email = f"authz-user-{uuid.uuid4().hex[:8]}@test.local"
        user = User(
            email=email,
            username=f"authz_user_{uuid.uuid4().hex[:8]}",
            hashed_password=pwd_context.hash("testpassword123"),
            is_active=True,
            is_superuser=False,
        )
        db.add(user)
        db.commit()
        db.refresh(user)

        db.add(
            UserEcosystemMembership(
                user_id=user.id,
                ecosystem_id=eco_a.id,
                role="member",
            )
        )
        db.commit()

        return user.id, eco_a.id, eco_b.id, email
    finally:
        db.close()


def _cleanup(user_id: int, ecosystem_ids: list[int]) -> None:
    db = SessionLocal()
    try:
        db.query(UserEcosystemMembership).filter(
            UserEcosystemMembership.user_id == user_id
        ).delete(synchronize_session=False)
        db.query(User).filter(User.id == user_id).delete(synchronize_session=False)
        db.query(Ecosystem).filter(Ecosystem.id.in_(ecosystem_ids)).delete(
            synchronize_session=False
        )
        db.commit()
    finally:
        db.close()


def _login(email: str) -> dict[str, str]:
    client = TestClient(app)
    login = client.post("/api/auth/login", json={"email": email, "password": "testpassword123"})
    assert login.status_code == 200, login.text
    token = login.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def test_credentials_summary_requires_authentication() -> None:
    client = TestClient(app)
    response = client.get("/api/credentials/summary")
    assert response.status_code == 401


def test_credentials_summary_denies_non_member_ecosystem() -> None:
    user_id, member_ecosystem_id, other_ecosystem_id, email = _create_member_with_two_ecosystems()
    try:
        headers = _login(email)
        headers["X-Ecosystem-ID"] = str(other_ecosystem_id)

        client = TestClient(app)
        response = client.get("/api/credentials/summary", headers=headers)
        assert response.status_code == 403
    finally:
        _cleanup(user_id, [member_ecosystem_id, other_ecosystem_id])


def test_secrets_provider_denies_non_member_ecosystem() -> None:
    user_id, member_ecosystem_id, other_ecosystem_id, email = _create_member_with_two_ecosystems()
    try:
        headers = _login(email)
        headers["X-Ecosystem-ID"] = str(other_ecosystem_id)

        client = TestClient(app)
        response = client.get("/api/secrets-providers", headers=headers)
        assert response.status_code == 403
    finally:
        _cleanup(user_id, [member_ecosystem_id, other_ecosystem_id])


def test_database_provider_config_requires_ecosystem_admin() -> None:
    user_id, member_ecosystem_id, other_ecosystem_id, email = _create_member_with_two_ecosystems()
    try:
        headers = _login(email)
        headers["X-Ecosystem-ID"] = str(member_ecosystem_id)

        client = TestClient(app)
        response = client.get(
            f"/api/database-providers/ecosystems/{member_ecosystem_id}/config",
            headers=headers,
        )
        assert response.status_code == 403
    finally:
        _cleanup(user_id, [member_ecosystem_id, other_ecosystem_id])


def test_user_search_denies_non_member_ecosystem() -> None:
    user_id, member_ecosystem_id, other_ecosystem_id, email = _create_member_with_two_ecosystems()
    try:
        headers = _login(email)
        headers["X-Ecosystem-ID"] = str(member_ecosystem_id)

        client = TestClient(app)
        response = client.get(
            f"/api/users/search?q=au&ecosystem_id={other_ecosystem_id}",
            headers=headers,
        )
        assert response.status_code == 403
    finally:
        _cleanup(user_id, [member_ecosystem_id, other_ecosystem_id])


def test_user_profile_response_does_not_include_api_key() -> None:
    user_id, member_ecosystem_id, other_ecosystem_id, email = _create_member_with_two_ecosystems()
    try:
        headers = _login(email)
        headers["X-Ecosystem-ID"] = str(member_ecosystem_id)

        client = TestClient(app)
        response = client.get(f"/api/users/{user_id}/profile", headers=headers)
        assert response.status_code == 200, response.text
        assert "api_key" not in response.json()
    finally:
        _cleanup(user_id, [member_ecosystem_id, other_ecosystem_id])


def test_oauth_client_registration_denies_cross_ecosystem_access() -> None:
    user_id, member_ecosystem_id, other_ecosystem_id, email = _create_member_with_two_ecosystems()
    db = SessionLocal()
    client_id = f"test-client-{uuid.uuid4().hex[:8]}"
    try:
        oauth_client = OAuth2Client(
            client_id=client_id,
            client_secret=f"secret-{uuid.uuid4().hex}",
            name="Cross-tenant Test Client",
            redirect_uris=["https://example.com/callback"],
            scopes=["read"],
            ecosystem_id=other_ecosystem_id,
            is_active=True,
        )
        db.add(oauth_client)
        db.commit()

        headers = _login(email)
        headers["X-Ecosystem-ID"] = str(member_ecosystem_id)

        client = TestClient(app)
        response = client.get(f"/api/oauth/register/{client_id}", headers=headers)
        assert response.status_code == 403
    finally:
        db.query(OAuth2Client).filter(OAuth2Client.client_id == client_id).delete(
            synchronize_session=False
        )
        db.commit()
        db.close()
        _cleanup(user_id, [member_ecosystem_id, other_ecosystem_id])


def test_prompt_preview_denies_cross_ecosystem_agent() -> None:
    user_id, member_ecosystem_id, other_ecosystem_id, email = _create_member_with_two_ecosystems()
    db = SessionLocal()
    agent_id = None
    try:
        agent = Agent(
            slug=f"authz-agent-{uuid.uuid4().hex[:8]}",
            name="Cross Tenant Agent",
            ecosystem_id=other_ecosystem_id,
            provider="openai",
            model="test-model",
            tools=[],
            enabled=True,
        )
        db.add(agent)
        db.commit()
        db.refresh(agent)
        agent_id = agent.id

        headers = _login(email)
        headers["X-Ecosystem-ID"] = str(member_ecosystem_id)

        client = TestClient(app)
        response = client.post(
            "/api/prompts/preview",
            json={"agent_id": agent_id},
            headers=headers,
        )
        assert response.status_code == 403
    finally:
        if agent_id is not None:
            db.query(Agent).filter(Agent.id == agent_id).delete(synchronize_session=False)
            db.commit()
        db.close()
        _cleanup(user_id, [member_ecosystem_id, other_ecosystem_id])


def test_comments_create_denies_non_member_ecosystem() -> None:
    user_id, member_ecosystem_id, other_ecosystem_id, email = _create_member_with_two_ecosystems()
    try:
        headers = _login(email)
        headers["X-Ecosystem-ID"] = str(other_ecosystem_id)

        client = TestClient(app)
        response = client.post(
            "/api/comments",
            json={"subject_type": "content", "subject_id": 1, "text": "test"},
            headers=headers,
        )
        assert response.status_code == 403
    finally:
        _cleanup(user_id, [member_ecosystem_id, other_ecosystem_id])


def test_reactions_add_denies_non_member_ecosystem() -> None:
    user_id, member_ecosystem_id, other_ecosystem_id, email = _create_member_with_two_ecosystems()
    try:
        headers = _login(email)
        headers["X-Ecosystem-ID"] = str(other_ecosystem_id)

        client = TestClient(app)
        response = client.post(
            "/api/reactions",
            json={"subject_type": "content", "subject_id": 1, "reaction_type": "like"},
            headers=headers,
        )
        assert response.status_code == 403
    finally:
        _cleanup(user_id, [member_ecosystem_id, other_ecosystem_id])


def test_rlhf_add_denies_non_member_ecosystem() -> None:
    user_id, member_ecosystem_id, other_ecosystem_id, email = _create_member_with_two_ecosystems()
    try:
        headers = _login(email)
        headers["X-Ecosystem-ID"] = str(other_ecosystem_id)

        client = TestClient(app)
        response = client.post(
            "/api/rlhf",
            json={"message_id": 1, "reaction_type": "helpful"},
            headers=headers,
        )
        assert response.status_code == 403
    finally:
        _cleanup(user_id, [member_ecosystem_id, other_ecosystem_id])


def test_social_feed_denies_non_member_ecosystem() -> None:
    user_id, member_ecosystem_id, other_ecosystem_id, email = _create_member_with_two_ecosystems()
    try:
        headers = _login(email)
        headers["X-Ecosystem-ID"] = str(other_ecosystem_id)

        client = TestClient(app)
        response = client.get("/api/social/feed", headers=headers)
        assert response.status_code == 403
    finally:
        _cleanup(user_id, [member_ecosystem_id, other_ecosystem_id])


def test_email_analytics_providers_denies_non_member_ecosystem() -> None:
    user_id, member_ecosystem_id, other_ecosystem_id, email = _create_member_with_two_ecosystems()
    try:
        headers = _login(email)
        headers["X-Ecosystem-ID"] = str(member_ecosystem_id)

        client = TestClient(app)
        response = client.get(f"/api/email/providers?ecosystem_id={other_ecosystem_id}", headers=headers)
        assert response.status_code == 403
    finally:
        _cleanup(user_id, [member_ecosystem_id, other_ecosystem_id])


def test_rag_collections_denies_non_member_ecosystem() -> None:
    user_id, member_ecosystem_id, other_ecosystem_id, email = _create_member_with_two_ecosystems()
    try:
        headers = _login(email)
        headers["X-Ecosystem-ID"] = str(member_ecosystem_id)

        client = TestClient(app)
        response = client.get(f"/api/rag/collections?ecosystem_id={other_ecosystem_id}", headers=headers)
        assert response.status_code == 403
    finally:
        _cleanup(user_id, [member_ecosystem_id, other_ecosystem_id])


def test_storage_providers_denies_non_member_ecosystem() -> None:
    user_id, member_ecosystem_id, other_ecosystem_id, email = _create_member_with_two_ecosystems()
    try:
        headers = _login(email)
        headers["X-Ecosystem-ID"] = str(member_ecosystem_id)

        client = TestClient(app)
        response = client.get(f"/api/storage/providers?ecosystem_id={other_ecosystem_id}", headers=headers)
        assert response.status_code == 403
    finally:
        _cleanup(user_id, [member_ecosystem_id, other_ecosystem_id])


def test_metrics_summary_denies_non_member_ecosystem() -> None:
    user_id, member_ecosystem_id, other_ecosystem_id, email = _create_member_with_two_ecosystems()
    try:
        headers = _login(email)
        headers["X-Ecosystem-ID"] = str(member_ecosystem_id)

        client = TestClient(app)
        response = client.get(f"/api/metrics/summary?ecosystem_id={other_ecosystem_id}", headers=headers)
        assert response.status_code in (403, 404)
    finally:
        _cleanup(user_id, [member_ecosystem_id, other_ecosystem_id])


def test_security_scans_denies_non_member_ecosystem() -> None:
    user_id, member_ecosystem_id, other_ecosystem_id, email = _create_member_with_two_ecosystems()
    try:
        headers = _login(email)
        headers["X-Ecosystem-ID"] = str(member_ecosystem_id)

        client = TestClient(app)
        response = client.get(f"/api/security/scans?ecosystem_id={other_ecosystem_id}", headers=headers)
        assert response.status_code == 403
    finally:
        _cleanup(user_id, [member_ecosystem_id, other_ecosystem_id])


def test_tracing_jaeger_denies_non_member_ecosystem() -> None:
    user_id, member_ecosystem_id, other_ecosystem_id, email = _create_member_with_two_ecosystems()
    try:
        headers = _login(email)
        headers["X-Ecosystem-ID"] = str(member_ecosystem_id)

        client = TestClient(app)
        response = client.get(
            f"/api/tracing/jaeger/traces?ecosystem_id={other_ecosystem_id}",
            headers=headers,
        )
        assert response.status_code == 403
    finally:
        _cleanup(user_id, [member_ecosystem_id, other_ecosystem_id])


def test_workflows_analytics_summary_denies_non_member_ecosystem() -> None:
    user_id, member_ecosystem_id, other_ecosystem_id, email = _create_member_with_two_ecosystems()
    try:
        headers = _login(email)
        headers["X-Ecosystem-ID"] = str(member_ecosystem_id)

        client = TestClient(app)
        response = client.get(
            f"/api/workflows/analytics/summary?ecosystem_id={other_ecosystem_id}",
            headers=headers,
        )
        assert response.status_code == 403
    finally:
        _cleanup(user_id, [member_ecosystem_id, other_ecosystem_id])


def test_workflows_analytics_nodes_denies_non_member_ecosystem() -> None:
    user_id, member_ecosystem_id, other_ecosystem_id, email = _create_member_with_two_ecosystems()
    try:
        headers = _login(email)
        headers["X-Ecosystem-ID"] = str(member_ecosystem_id)

        client = TestClient(app)
        response = client.get(
            f"/api/workflows/analytics/nodes?ecosystem_id={other_ecosystem_id}",
            headers=headers,
        )
        assert response.status_code == 403
    finally:
        _cleanup(user_id, [member_ecosystem_id, other_ecosystem_id])


def test_workflows_list_denies_non_member_header_ecosystem() -> None:
    user_id, member_ecosystem_id, other_ecosystem_id, email = _create_member_with_two_ecosystems()
    try:
        headers = _login(email)
        headers["X-Ecosystem-ID"] = str(other_ecosystem_id)

        client = TestClient(app)
        response = client.get("/api/workflows/", headers=headers)
        assert response.status_code == 403
    finally:
        _cleanup(user_id, [member_ecosystem_id, other_ecosystem_id])


def test_packages_diff_agent_denies_cross_ecosystem_target() -> None:
    user_id, member_ecosystem_id, other_ecosystem_id, email = _create_member_with_two_ecosystems()
    try:
        headers = _login(email)
        headers["X-Ecosystem-ID"] = str(member_ecosystem_id)

        client = TestClient(app)
        response = client.get(
            f"/api/packages/diff/agent?package_path=imports/packages/platform/agents/admin&target_ecosystem_id={other_ecosystem_id}",
            headers=headers,
        )
        assert response.status_code == 403
    finally:
        _cleanup(user_id, [member_ecosystem_id, other_ecosystem_id])


def test_tools_registry_requires_authentication() -> None:
    client = TestClient(app)
    response = client.get("/api/tools/registry")
    assert response.status_code == 401


def test_tools_registry_denies_non_member_ecosystem() -> None:
    user_id, member_ecosystem_id, other_ecosystem_id, email = _create_member_with_two_ecosystems()
    try:
        headers = _login(email)
        headers["X-Ecosystem-ID"] = str(member_ecosystem_id)

        client = TestClient(app)
        response = client.get(f"/api/tools/registry?ecosystem_id={other_ecosystem_id}", headers=headers)
        assert response.status_code == 403
    finally:
        _cleanup(user_id, [member_ecosystem_id, other_ecosystem_id])


def test_ecosystem_branding_direct_denies_non_member_ecosystem() -> None:
    user_id, member_ecosystem_id, other_ecosystem_id, email = _create_member_with_two_ecosystems()
    try:
        headers = _login(email)
        headers["X-Ecosystem-ID"] = str(member_ecosystem_id)

        client = TestClient(app)
        response = client.post(
            f"/api/ecosystems/{other_ecosystem_id}/generate-branding/direct",
            json={"image_type": "logo", "force": False},
            headers=headers,
        )
        assert response.status_code == 403
    finally:
        _cleanup(user_id, [member_ecosystem_id, other_ecosystem_id])


def test_voice_modes_ecosystem_get_denies_non_member() -> None:
    user_id, member_ecosystem_id, other_ecosystem_id, email = _create_member_with_two_ecosystems()
    try:
        headers = _login(email)
        headers["X-Ecosystem-ID"] = str(member_ecosystem_id)

        client = TestClient(app)
        response = client.get(f"/api/voice-modes/ecosystem/{other_ecosystem_id}", headers=headers)
        assert response.status_code == 403
    finally:
        _cleanup(user_id, [member_ecosystem_id, other_ecosystem_id])


def test_voice_modes_ecosystem_put_denies_non_member() -> None:
    user_id, member_ecosystem_id, other_ecosystem_id, email = _create_member_with_two_ecosystems()
    try:
        headers = _login(email)
        headers["X-Ecosystem-ID"] = str(member_ecosystem_id)

        client = TestClient(app)
        response = client.put(
            f"/api/voice-modes/ecosystem/{other_ecosystem_id}",
            json={"mode": "traditional"},
            headers=headers,
        )
        assert response.status_code == 403
    finally:
        _cleanup(user_id, [member_ecosystem_id, other_ecosystem_id])


def test_agent_consent_analytics_denies_non_member_ecosystem() -> None:
    user_id, member_ecosystem_id, other_ecosystem_id, email = _create_member_with_two_ecosystems()
    try:
        headers = _login(email)
        headers["X-Ecosystem-ID"] = str(member_ecosystem_id)

        client = TestClient(app)
        response = client.get(
            f"/agents/consent-analytics?ecosystem_id={other_ecosystem_id}",
            headers=headers,
        )
        assert response.status_code in (403, 422)
    finally:
        _cleanup(user_id, [member_ecosystem_id, other_ecosystem_id])


def test_timeline_ecosystem_denies_non_member() -> None:
    user_id, member_ecosystem_id, other_ecosystem_id, email = _create_member_with_two_ecosystems()
    try:
        headers = _login(email)
        headers["X-Ecosystem-ID"] = str(member_ecosystem_id)

        client = TestClient(app)
        response = client.get(f"/api/timeline/ecosystem/{other_ecosystem_id}", headers=headers)
        assert response.status_code == 403
    finally:
        _cleanup(user_id, [member_ecosystem_id, other_ecosystem_id])


def test_comments_list_denies_non_member_ecosystem() -> None:
    user_id, member_ecosystem_id, other_ecosystem_id, email = _create_member_with_two_ecosystems()
    try:
        headers = _login(email)
        headers["X-Ecosystem-ID"] = str(other_ecosystem_id)

        client = TestClient(app)
        response = client.get(
            "/api/comments?subject_type=content&subject_id=1",
            headers=headers,
        )
        assert response.status_code == 403
    finally:
        _cleanup(user_id, [member_ecosystem_id, other_ecosystem_id])
