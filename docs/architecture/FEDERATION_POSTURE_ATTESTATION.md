# Federation Posture Attestation

**Status:** Phase 1 shipped (read-only emit + verify, loopback-testable on one node).
**Code:** `modules/federation/posture/`, `modules/federation/doc_signing.py`
**Config:** `imports/packages/platform/system/federation_posture.yaml`
**Endpoint:** `GET /api/public/posture` (discoverable via the Instance Card's `endpoints.posture_url`)

## What this is

A federation node emits a **signed, versioned posture document** describing how
it is configured, so peers can weigh how robustly it is governed. The document
is an extensible list of **facets**. The first facet is `governance_agents`:
*which oversight/governance agents the node runs — active, in their default
branch, with verifiable platform package provenance.*

A node that can prove "I run the genuine, platform-signed Ethicist + Philosopher
+ Robopsychologist, active and unforked" is making a **checkable** claim, not a
boast. That is the robustness signal.

This is deliberately **not** a self-assigned "security score." The node emits
verifiable facts; receiving peers decide how to weight them into their own
`FederatedPeer.reputation_score` / `trust_level`.

## Trust model — two independent signatures compose

| Signature | Key | Proves | Lives |
|-----------|-----|--------|-------|
| **Platform manifest (release root)** | the pinned platform **release root** public key (`keys/manifest_root_public.pem`); private half is a release secret held off-box | a package is the genuine, platform-authored canonical artifact (identity, capabilities, system-flag) | embedded in each agent's `manifest.json`, travels with the package; receiver verifies against the **pinned root** |
| **Node instance** | per-install Ed25519 identity (`PlatformInstanceService`, the Instance Card key) | *this* node asserts this posture now, bound to its persistent reputation | wraps the whole posture document |

> **Trust model is LOCKED to (B) platform release root key.** See "Manifest signing trust model" below. Until the root key is provisioned, verification falls back to the per-environment key and reports `root_pinned=false` (integrity only, not canonical authenticity).

A receiver verifies in layers:

1. **Node signature** — the document was signed by the key it carries
   (`doc_signing.verify_signed_document`).
2. **Identity binding** — that key equals the `public_key` / `instance_id` the
   receiver learned from the peer's **Instance Card** (`expected_public_key`).
   A valid-but-unknown key is flagged `identity_bound=False`.
3. **Per-facet evidence** — for `governance_agents`, each agent's embedded,
   platform-signed `manifest.json` is re-verified against the **pinned platform
   release root key** — independent of anything the emitting node claimed. If no
   root key is pinned (e.g. dev), it falls back to the per-environment key and
   flags `root_pinned=false` (integrity only — a node could have re-signed a
   fork with its own key).

Live-state claims (`active`, `default_branch`) are **node-asserted**: surfaced,
not independently provable from a single document. A receiver that wants to
harden them can round-trip (e.g. invoke the agent) — out of scope for v1.

## Claim strength (what is and isn't attested today)

The platform manifest signature covers the agent's **identity, declared
capabilities, system-flag, model/provider** — *not* its `persona`/`instructions`
(those live in `agent.yaml`, which the manifest does not yet hash). So today:

| Claim | Strength |
|-------|----------|
| genuine, platform-authored package (provenance) | **cryptographic** |
| declared capabilities / role | **cryptographic** |
| default branch (`forked_from_id IS NULL`) | node-asserted |
| active (enabled ∧ not disabled/maintenance per `DegradationState`) | node-asserted |
| **instructions/persona unmodified** | **not yet attested** → Phase 2 |

Phase 2 closes the last row by adding a `content_digest` (sha256 of `agent.yaml`)
into the manifest *before signing*, so the existing signature transitively
covers the content. The schema already carries `provenance.content_digest`
(currently `null`) and the verifier already plumbs `content_attested` counts —
it lights up automatically once manifests are re-signed with the digest.

## Manifest signing trust model (LOCKED: B — platform release root key)

The provenance claim ("genuine canonical platform agent") is only meaningful
federation-wide if the manifest signing key is a **stable platform identity**,
not a per-node key. There are two possible models:

- **(A) Pairwise / per-node** — each node mints its own manifest key; peers
  exchange/pin public keys (`keys/federation/{instance_id}.pem`, via `lf`
  federation export/import). Provenance is reputational ("a peer I trust
  vouches"); it can't distinguish a genuine agent from a re-signed fork.
- **(B) Platform release root key** — **chosen.** One long-lived keypair signs
  the canonical bundle at release; its public half is pinned/distributed as a
  root of trust. Anyone can verify "genuine platform-authored agent" with no
  pairwise exchange. Per-node instance signatures (above) layer on top.

### Current reality vs. the target (the gap to close before launch)

Today the manifest key is **per-environment and ephemeral**: `lf reset`
(`reset.go` → `ensurePackagesSigned`) generates `keys/manifest_private.pem` if
absent and **re-signs the whole bundle**. The committed `keys/manifest_public.pem`
(fingerprint `a1963691e662495c`) is just a dev machine's key that got committed,
not a managed identity. `keys/manifest_private.pem` is `.gitignore`d. None of
these keys is in `config/api_keys.yaml` or the credential system — they are bare
PEM files under `keys/`.

### Launch lock-list (model B)

1. **Generate one platform release keypair.** Store the **private** key as a
   release secret in a secret manager / offline HSM — held by the release owner,
   **never on prod VMs**, never in the repo, never in `api_keys.yaml`. Treat it
   like a code-signing key.
2. **Sign the canonical bundle at release** with that key; publish the **public**
   half as `keys/manifest_root_public.pem` (pinned, shipped to every node) — the
   verifier already prefers this path over the per-env key.
3. **Make `lf reset` verify-only in prod.** Today it silently regenerates +
   re-signs on any environment missing the private key, which *forks the signing
   identity*. Gate generation/re-signing to dev (`get_current_environment()`);
   prod must ship the pre-signed bundle + root public key and **hard-fail** if a
   manifest doesn't verify. (Follow-up; touches `reset.go`.)
4. **Decide rotation + distribution** of the root public key to nodes and peers
   (pin in code/config; the federation export/import can still carry it).
5. **Wire the receiver to the chosen key source.** Cross-node verification must
   use the pinned root (done — `_load_manifest_verifier`); the
   `provenance_root_pinned` flag reports whether a real root was used.

Until step 2 lands, every verification honestly reports `root_pinned=false`.

## The document (wire format)

```jsonc
{
  "posture_version": "v1",
  "instance_id": "<uuid>",            // added + signed by the node
  "public_key": "<b64>",              // node identity key (verify against Instance Card)
  "key_version": 1,
  "generated_at": "<iso8601>",
  "facets": [
    {
      "type": "governance_agents",
      "schema_version": 1,
      "data": {
        "roles_present": ["ethics_oversight", "agent_psychology", "governance_philosophy"],
        "summary": { "total": 3, "active": 3, "default_branch": 3,
                     "provenance_verified": 3, "content_attested": 0 },
        "agents": [
          {
            "slug": "ethicist", "canonical_id": "...", "display_name": "Ethicist",
            "ecosystem": "admin", "roles": ["ethics_oversight"],
            "capabilities": ["ethics", "safety_escalation", "consent_auditing", ...],
            "is_platform_agent": true, "active": true, "degradation_status": "healthy",
            "default_branch": true,
            "provenance": {
              "found": true, "package_id": "ethicist", "version": "1.0.0",
              "signed": true, "signer": "LaborForge Platform <...>",
              "key_fingerprint": "a1963691e662495c",
              "self_verified": true, "content_digest": null,
              "manifest": { /* full signed manifest — peer re-verifies this */ }
            }
          }
        ]
      }
    }
  ],
  "signature_algorithm": "ed25519",
  "signature": "<b64>"               // node signature over everything above
}
```

**Forward-compatibility contract:** receivers MUST ignore facet `type`s they
don't recognise. That is what lets new facets ship without breaking older peers.

## Who counts as a "governance agent" — config, not code

`imports/packages/platform/system/federation_posture.yaml` is the single source
of truth. It declares **roles** with declarative matchers against the *live*
agent (capability / tag / slug). No agent names are hardcoded in Python, and no
manifest re-sign is required to change the set. Because matching is by
capability, a tenant's own agent that declares `consent_auditing` is picked up
by the `ethics_oversight` role automatically — the registry is tenant-agnostic.

## Extending it — adding a new facet

1. Write a `FacetBuilder` subclass (`base.py`): set `facet_type` +
   `schema_version`, implement `build(ctx) -> PostureFacet | None`.
2. Register it in `facets/__init__.py` (`registry.register(...)`).
3. Done — the envelope, node signing, the public endpoint, and the receiver's
   ignore-unknown behaviour are unchanged. A builder that raises is logged and
   omitted; one broken facet never takes down the document.

Candidate future facets: `data_residency`, `mode_enforcement` (operating-mode
posture), `compliance_attestations`, `integrity_summary`.

## Data flow

```
EMIT (any node)
  GET /api/public/posture
    → PostureService.build_local()
        → run registered FacetBuilders  (governance_agents: roles ∩ live agents,
                                          + DegradationState + on-disk manifest provenance)
        → PlatformInstanceService.sign_posture_document()   (node Ed25519 key)

RECEIVE (a peer, or this node in loopback self-test)
  PostureService.fetch_and_verify_remote(base_url, expected_*)   ← from FederatedPeer
    → verify_posture_document()
        1. node signature   2. identity binding   3. per-agent platform-manifest re-verify
    → PostureService.ingest_into_peer()   → FederatedPeer.capabilities['posture']  (no migration)
```

## Testing without a second instance

`PostureService.self_test()` builds the local document, round-trips it through
JSON, and verifies it as a peer would — using this node's own Instance Card
identity as the `expected` identity. One dev instance exercises the entire
emit→verify path. When a second instance is deployed, the identical verification
runs against the real peer via `fetch_and_verify_remote` — no code change.

Tests: `tests/unit/federation/posture/` (doc signing, role matching, on-disk
provenance, receiver verification incl. forgery rejection, DB-backed loopback).

## Roadmap

- **Phase 1 (shipped):** facet substrate + `governance_agents` + node signing +
  public endpoint + Instance Card link + receiver verify/ingest + loopback. No
  DB migration; provenance is identity/capability-attested.
- **Launch gate (model B provisioning):** the trust-model lock-list above —
  release keypair + custody, sign the bundle, pin `manifest_root_public.pem`,
  and make `lf reset` verify-only in prod. Until done, `root_pinned=false`.
- **Phase 2:** `content_digest` in the manifest (re-sign bundle with the release
  key) → "instructions unmodified" becomes cryptographic.
- **Phase 3:** fold verified posture into `reputation_score` / `trust_level`
  on the peer-verify path; surface in admin/discovery.
