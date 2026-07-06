"""Governance profiles — the executable proof that the autonomy spectrum
is pure policy (AEP spine §0).

Loads the REAL seeded artifacts (oversight_profiles.yaml,
data_residency_policies.yaml, oversight_policy.yaml) and runs them through
the REAL resolvers: the sovereign and fully-autonomous postures must
produce the promised decisions on the same platform code. No DB, no LLM —
the cascade is simulated exactly as CascadingConfigManager would merge it
(platform document ⊕ tenant overlay via deep_merge_dicts).
"""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from modules.seed_governance import (
    load_data_residency_policies,
    load_oversight_profiles,
    seed_data_residency_policies,
)
from modules.services.entity_management import deep_merge_dicts
from modules.services.oversight_policy_service import (
    OversightPolicyService,
    _load_platform_yaml,
    reset_oversight_yaml_cache,
)

POLICY_MOD = "modules.services.oversight_policy_service"


def _decide(capability, tenant_overlay, *, env="prod"):
    """Real platform document ⊕ tenant overlay, through the real resolver."""
    reset_oversight_yaml_cache()
    platform = _load_platform_yaml()
    assert platform, "oversight_policy.yaml must load for the spectrum test"
    merged = deep_merge_dicts(dict(platform), dict(tenant_overlay))

    db = MagicMock()
    db.query.return_value.filter.return_value.first.return_value = None  # no residency row
    manager = MagicMock()
    manager.return_value.get_oversight_config.return_value = (merged, "ecosystem", False)
    with patch(f"{POLICY_MOD}.CascadingConfigManager", manager), \
         patch(f"{POLICY_MOD}.get_current_environment", return_value=env):
        return OversightPolicyService(db, ecosystem_id=7).decide(capability)


# ---------------------------------------------------------------------------
# The spectrum
# ---------------------------------------------------------------------------


class TestSovereignProfile:
    def setup_method(self):
        self.profile = load_oversight_profiles()["sovereign"]["oversight"]

    def test_enforcement_is_binding(self):
        d = _decide("content.create", self.profile)
        assert d.enforcement == "enforced"

    def test_outward_facing_blocks_on_humans(self):
        d = _decide("communication.send", self.profile)
        assert d.level == "human_approval"
        assert d.requires_gate and d.human_in_loop and d.is_binding

    def test_execution_surfaces_forbidden(self):
        assert _decide("terminal.execute", self.profile).level == "forbidden"
        assert _decide("vm.provision", self.profile).level == "forbidden"

    def test_knowledge_work_stays_human_free(self):
        d = _decide("content.create", self.profile)
        assert d.level == "observed"
        assert not d.human_in_loop

    def test_scope_creation_keeps_platform_pin(self):
        # Profile sets admin.* -> human_approval; the platform document's
        # EXACT admin.create_ecosystem pin must win on specificity.
        d = _decide("admin.create_ecosystem", self.profile)
        assert d.level == "dual_control"


class TestFullyAutonomousProfile:
    def setup_method(self):
        self.profile = load_oversight_profiles()["fully_autonomous"]["oversight"]

    def test_everything_runs_human_free_outside_floor_environments(self):
        # In dev (no environment floors) the profile is fully human-free.
        for capability in (
            "content.create", "communication.send", "web.fetch",
            "admin.diagnostics", "security.scan", "packages.install",
        ):
            d = _decide(capability, self.profile, env="dev")
            assert not d.human_in_loop, (capability, d.level)

    def test_prod_environment_floors_survive_even_this_profile(self):
        # The governance law: floors come from contexts that constrain
        # without governing — a tenant profile cannot erase the platform's
        # prod floors. packages.* carries a prod floor in the platform
        # document, so it rises above the profile's "observed" in prod.
        prod_floors = _load_platform_yaml().get("environment_floors", {}).get("prod", {})
        assert prod_floors, "platform document should carry prod floors"
        pattern, floor_level = next(iter(prod_floors.items()))
        capability = pattern.replace(".*", ".something")
        d = _decide(capability, self.profile, env="prod")
        assert d.level == floor_level
        assert any(f.startswith("environment:prod:") for f in d.floors_applied)

    def test_authoring_is_fully_autonomous(self):
        assert _decide("content.create", self.profile).level == "autonomous"
        assert _decide("communication.send", self.profile).level == "autonomous"

    def test_cannot_lower_enforcement_below_platform(self):
        # Platform document says log_only; the profile doesn't (and must
        # not be able to) lower it to disabled.
        d = _decide("content.create", self.profile)
        assert d.enforcement == _load_platform_yaml().get("enforcement")

    def test_scope_creation_still_pinned_at_dual_control(self):
        # THE invariant: even maximum autonomy cannot accidentally de-gate
        # scope creation — the platform's exact pin beats the profile's
        # admin.* wildcard on specificity.
        d = _decide("admin.create_ecosystem", self.profile)
        assert d.level == "dual_control"
        d = _decide("admin.create_user", self.profile)
        assert d.level == "dual_control"

    def test_environment_floor_no_longer_bites_overridden_categories(self):
        # Profile pins terminal.* to observed via the tenant overlay; the
        # prod environment floor raises it back. Floors are raise-only and
        # tenant overlays don't erase them — document the real semantics.
        d = _decide("terminal.execute", self.profile, env="prod")
        platform_floor = (
            _load_platform_yaml().get("environment_floors", {})
            .get("prod", {})
            .get("terminal.*")
        )
        if platform_floor:
            assert d.level == platform_floor
        else:
            assert d.level == "observed"


# ---------------------------------------------------------------------------
# Residency policies — seeds tie to the enforcement service
# ---------------------------------------------------------------------------


class TestSeededResidencyPolicies:
    def test_canadian_sovereign_shape(self):
        policy = load_data_residency_policies()["canadian-sovereign"]
        cfg = policy["strategy_config"]
        assert "northamerica-northeast1" in cfg["allowed_regions"]
        assert cfg["on_violation"] == "reject"
        assert "PIPEDA" in cfg["compliance_frameworks"]
        assert "ITSG-33" in cfg["compliance_frameworks"]

    def _service_with(self, strategy):
        from modules.services.data_residency_service import DataResidencyService

        row = SimpleNamespace(
            policy=SimpleNamespace(
                policy_name="seeded", is_active=True, strategy_config=strategy,
            ),
            custom_strategy_config=None,
        )
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = row
        return DataResidencyService(db, ecosystem_id=7)

    def test_sovereign_policy_rejects_cross_region(self):
        strategy = load_data_residency_policies()["canadian-sovereign"]["strategy_config"]
        svc = self._service_with(strategy)
        assert not svc.check_region("us-east1").allowed
        assert svc.check_region("northamerica-northeast2").allowed

    def test_advisory_policy_warns_but_proceeds(self):
        strategy = load_data_residency_policies()["canadian-advisory"]["strategy_config"]
        decision = self._service_with(strategy).check_region("us-east1")
        assert decision.violation and decision.allowed and not decision.enforced


# ---------------------------------------------------------------------------
# Seed-state validation — the actual shipped ecosystem.yaml governance
# ---------------------------------------------------------------------------
# Guards the seeded tenant postures: every referenced profile/policy name
# must resolve (the seeder only WARNS on unknowns — a typo here would
# otherwise surface silently at reset), every inline overlay must use valid
# ladder vocabulary, and no seeded ecosystem may ship binding enforcement
# (the platform soaks in log_only; `sovereign` stays a template until a
# real sovereign tenant adopts it deliberately).


def _seeded_ecosystem_docs():
    import yaml as _yaml

    from modules.seed_governance import _find_ecosystem_yamls

    docs = {}
    for path in _find_ecosystem_yamls():
        with open(path, "r", encoding="utf-8") as fp:
            doc = _yaml.safe_load(fp) or {}
        docs[str(doc.get("slug") or path.parent.name)] = doc
    return docs


class TestSeededTenantGovernance:
    def setup_method(self):
        self.docs = _seeded_ecosystem_docs()
        self.profiles = load_oversight_profiles()
        self.policies = load_data_residency_policies()

    def test_ecosystems_discovered(self):
        assert len(self.docs) >= 5, sorted(self.docs)

    def test_every_governance_reference_resolves(self):
        for slug, doc in self.docs.items():
            governance = doc.get("governance") or {}
            profile = governance.get("oversight_profile")
            if profile:
                assert profile in self.profiles, (slug, profile, sorted(self.profiles))
            policy = governance.get("data_residency_policy")
            if policy:
                assert policy in self.policies, (slug, policy, sorted(self.policies))

    def test_inline_overlays_use_valid_vocabulary(self):
        from modules.services.oversight_policy_service import OVERSIGHT_LEVEL_RANKS

        for slug, doc in self.docs.items():
            overlay = (doc.get("settings") or {}).get("oversight")
            if not isinstance(overlay, dict):
                continue
            for pattern, level in (overlay.get("capabilities") or {}).items():
                assert level in OVERSIGHT_LEVEL_RANKS, (slug, pattern, level)

    def test_no_seeded_ecosystem_ships_binding_enforcement(self):
        # Launch safety: the platform-wide soak is log_only. Profiles that
        # carry `enforcement: enforced` (sovereign) must not be adopted by
        # any seeded ecosystem yet, and no inline overlay may set it.
        for slug, doc in self.docs.items():
            governance = doc.get("governance") or {}
            profile_name = governance.get("oversight_profile")
            if profile_name:
                profile = self.profiles.get(profile_name, {}).get("oversight", {})
                assert profile.get("enforcement") != "enforced", (
                    slug, profile_name,
                    "seeded tenants must not adopt binding enforcement yet",
                )
            overlay = (doc.get("settings") or {}).get("oversight") or {}
            assert overlay.get("enforcement") != "enforced", (slug,)

    def test_expected_tenant_postures_present(self):
        # The eyeballed seed-state — a future accidental deletion of these
        # blocks should fail loudly, not silently revert a tenant's posture.
        def governance(slug):
            return self.docs.get(slug, {}).get("governance") or {}

        assert governance("social").get("oversight_profile") == "fully_autonomous"
        assert governance("eric").get("oversight_profile") == "fully_autonomous"
        # Sonder Uncertainly carries BOTH shapes: the autonomy profile and
        # the Canadian residency assertion (a Canadian author tenant) —
        # exercising the combined profile+residency posture.
        assert governance("sonder-uncertainly").get("oversight_profile") == "fully_autonomous"
        assert governance("sonder-uncertainly").get("data_residency_policy") == "canadian-advisory"
        polygone_overlay = (self.docs["polygone"].get("settings") or {}).get("oversight")
        assert polygone_overlay["capabilities"]["integration.*"] == "agent_review"
        # Control group: platform defaults, no governance block. The
        # Canadian framing is deliberately NOT on hipster-energy — not the
        # tenant's brand.
        for slug in ("admin", "athenaeum", "hipster-energy"):
            if slug in self.docs:
                assert not self.docs[slug].get("governance"), slug

    def test_polygone_overlay_resolves_through_real_resolver(self):
        overlay = (self.docs["polygone"].get("settings") or {}).get("oversight")
        d = _decide("integration.project", overlay)
        assert d.level == "agent_review"
        assert not d.human_in_loop  # L2: oversight without humans


class TestCapabilityPins:
    """The P3 create-capabilities ship with their gating pins + taxonomy
    leaves — without the exact leaves, discovery can't tag the tools and
    the pins never match at dispatch (the #800 lesson)."""

    def test_new_capability_pins_present(self):
        reset_oversight_yaml_cache()
        caps = _load_platform_yaml().get("capabilities", {})
        assert caps.get("org.create_team") == "agent_review"
        assert caps.get("content.create_category") == "observed"
        assert caps.get("testing.create_eval_dataset") == "observed"
        assert caps.get("admin.create_ecosystem") == "dual_control"
        assert caps.get("admin.create_user") == "dual_control"

    def test_new_taxonomy_leaves_present(self):
        import yaml as _yaml

        from modules.import_path_resolver import get_system_file

        with open(
            get_system_file("capability_taxonomy.yaml"), encoding="utf-8"
        ) as fp:
            taxonomy = _yaml.safe_load(fp)
        assert "create_category" in taxonomy["content"]
        assert "create_team" in taxonomy["org"]
        assert "create_eval_dataset" in taxonomy["testing"]
        assert "create_team" in taxonomy["org"]["create_team"]["keywords"]


# ---------------------------------------------------------------------------
# Seeder mechanics
# ---------------------------------------------------------------------------


class TestSeeder:
    def test_residency_policy_upsert_creates_then_updates(self):
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = None
        result = seed_data_residency_policies(db)
        assert result["created"] == len(load_data_residency_policies())
        assert result["errors"] == []
        assert db.add.call_count == result["created"]

        existing = SimpleNamespace()
        db2 = MagicMock()
        db2.query.return_value.filter.return_value.first.return_value = existing
        result2 = seed_data_residency_policies(db2)
        assert result2["updated"] == len(load_data_residency_policies())
        db2.add.assert_not_called()

    def test_unknown_profile_reports_error_not_crash(self):
        from modules.seed_governance import _apply_oversight_profile

        eco = SimpleNamespace(id=7, slug="t", settings={})
        ok, err = _apply_oversight_profile(MagicMock(), eco, "nope", load_oversight_profiles())
        assert not ok and "unknown oversight_profile" in err

    def test_profile_is_base_tenant_keys_win(self):
        from modules.seed_governance import _apply_oversight_profile

        eco = SimpleNamespace(
            id=7, slug="t",
            settings={"oversight": {"capabilities": {"communication.*": "notify"}}},
        )
        with patch(
            "modules.services.entity_management.EcosystemService"
        ) as ES:
            ES.return_value.update.return_value = SimpleNamespace(success=True, error=None)
            ok, err = _apply_oversight_profile(
                MagicMock(), eco, "sovereign", load_oversight_profiles(),
            )
        assert ok, err
        _, kwargs = ES.return_value.update.call_args
        merged = kwargs["settings"]["oversight"]
        # Tenant's explicit choice survives the profile...
        assert merged["capabilities"]["communication.*"] == "notify"
        # ...while profile keys the tenant didn't set are applied.
        assert merged["enforcement"] == "enforced"
        assert merged["capabilities"]["terminal.*"] == "forbidden"

    def test_attach_residency_unknown_policy_errors_cleanly(self):
        from modules.seed_governance import _attach_residency_policy

        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = None
        ok, err = _attach_residency_policy(db, 7, "nope")
        assert not ok and "unknown/inactive" in err
