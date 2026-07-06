# LaborForge Federation Identity & Attestation Standard (v1)

**Status:** Draft for launch. Supersedes/absorbs the v0 native posture document
([FEDERATION_POSTURE_ATTESTATION.md](FEDERATION_POSTURE_ATTESTATION.md)).
**Audience:** LaborForge maintainers, federation peer implementers, and any
future steward of the platform as public infrastructure.

## 1. Purpose

Define the layered, signed, self-describing documents a LaborForge installation
publishes so peers (and standard tooling) can **discover** it, **verify** its
identity, and **weigh its trustworthiness** — at three granularities:
**instance**, **agent**, and **individual**.

Design stance (decided): **standards-native** — where an open standard exists
for a layer, our document *is* that standard rather than a bespoke shape we
translate to. We innovate only in the layer no standard covers: governance &
provenance of autonomous agents.

We are architecturally **Mastodon-shaped** federation (server-bound, peer-to-
peer; we already speak ActivityPub) with a **Bluesky-labeler-shaped** trust
layer (verifiable assertions peers subscribe to and weight) and a
**supply-chain-grade** provenance layer (in-toto/SLSA/TUF) for agents.

## 2. Standards we adopt (be where people expect)

| Concern | Standard | Spec |
|---|---|---|
| Identity (all tiers) | **W3C DID** + `did:web` | https://www.w3.org/TR/did-core/ · https://w3c-ccg.github.io/did-method-web/ |
| Attestation envelope | **W3C Verifiable Credentials 2.0** | https://www.w3.org/TR/vc-data-model-2.0/ |
| Signature/proof | **VC Data Integrity — `eddsa-jcs-2022`** (Ed25519 over RFC 8785 JCS) | https://www.w3.org/TR/vc-di-eddsa/ |
| Revocation/suspension | **W3C Bitstring Status List 1.0** | https://www.w3.org/TR/vc-bitstring-status-list/ |
| Instance self-description | **NodeInfo 2.1** | https://docs.funkwhale.audio/specs/nodeinfo21/index.html (FEP-f1d5) |
| Agent self-description | **A2A Agent Card** | https://a2a-protocol.org/latest/specification/ |
| Agent tool surface | **MCP** | (already implemented) |
| Package provenance | **in-toto Attestation / SLSA Provenance** | https://slsa.dev/provenance · in-toto ITE-6 |
| Key management / root of trust | **TUF** (mental model) | https://theupdateframework.io/ |
| Social interop | **ActivityPub** | (already implemented) |
| Discovery | **RFC 8615 `.well-known/`** | https://www.rfc-editor.org/rfc/rfc8615 |

## 3. The three tiers

Every tier has the same triad: a **DID** (identity), a **self-description card**
(in the domain-standard format), and zero or more **Verifiable Credentials**
(attestations about it). Documents nest: an instance VC may reference its
agents' DIDs; an agent's provenance VC references its package digest.

| Tier | DID | Self-description | Attestations (VCs) |
|---|---|---|---|
| **Instance** | `did:web:<host>` | **NodeInfo 2.1** + LaborForge instance card | **Posture VC** (governance_agents + future facets) |
| **Agent** | `did:web:<host>:agents:<slug>` | **A2A Agent Card** (+ MCP) | **Provenance VC** (in-toto subject+digest), **Operating-state VC** (active, mode, default_branch), future eval/oversight VCs |
| **Individual** *(lean)* | `did:web:<host>:users:<id>` | ActivityPub actor | **Role VC** (verified operator, authority scope) |

> Individual tier ships lean for launch: DID + one Role VC. Portable identity /
> credible-exit (moving a user DID off the install) is a deliberate fast-follow
> — the did:web identity is the forward-compatible hook for it.

## 4. Identity — `did:web`

- **Instance:** `did:web:node.example.org` resolves to
  `https://node.example.org/.well-known/did.json`.
- **Agent:** `did:web:node.example.org:agents:ethicist` resolves to
  `https://node.example.org/agents/ethicist/did.json`.
- The DID document carries the Ed25519 key as a **Multikey** verification
  method and the tier's service endpoints.

```jsonc
// https://node.example.org/.well-known/did.json   (instance)
{
  "@context": ["https://www.w3.org/ns/did/v1", "https://w3id.org/security/multikey/v1"],
  "id": "did:web:node.example.org",
  "verificationMethod": [{
    "id": "did:web:node.example.org#key-1",
    "type": "Multikey",
    "controller": "did:web:node.example.org",
    "publicKeyMultibase": "z6Mk..."          // Ed25519, multicodec
  }],
  "assertionMethod": ["did:web:node.example.org#key-1"],
  "service": [
    { "id": "#nodeinfo", "type": "NodeInfo",        "serviceEndpoint": "https://node.example.org/.well-known/nodeinfo" },
    { "id": "#posture",  "type": "LaborForgePosture","serviceEndpoint": "https://node.example.org/.well-known/laborforge/posture" },
    { "id": "#a2a",      "type": "A2A",             "serviceEndpoint": "https://node.example.org/a2a/v1" },
    { "id": "#agents",   "type": "LaborForgeAgentDirectory", "serviceEndpoint": "https://node.example.org/.well-known/laborforge/agents" }
  ]
}
```

The instance's existing Ed25519 identity (from `PlatformInstanceService`,
DB-backed, rotates on reset) is the key behind `#key-1`. Rotation is expressed
by publishing a new `verificationMethod` and retiring the old (peers re-resolve
the DID doc).

## 5. Attestation envelope — Verifiable Credentials 2.0

Every attestation is a VC. The **issuer is a DID** — `did:web:<host>` for self-
issued; a platform or third-party auditor DID for composable attestation
(Bluesky-labeler model). No schema change is needed to add third-party issuers;
verifiers simply decide which issuer DIDs they trust and how to weight them.

Our v0 **facets become VC claim types** in `credentialSubject`, preserving the
forward-compatible "ignore unknown types" rule via VC `@context` + `type`.

```jsonc
// Posture VC (instance tier) — what /.well-known/laborforge/posture returns
{
  "@context": [
    "https://www.w3.org/ns/credentials/v2",
    "https://laborforge.io/ns/federation/v1"
  ],
  "type": ["VerifiableCredential", "LaborForgePostureCredential"],
  "issuer": "did:web:node.example.org",
  "validFrom": "2026-06-15T00:00:00Z",
  "validUntil": "2026-06-22T00:00:00Z",          // short-lived; re-issued on a schedule
  "credentialStatus": {                           // Bitstring Status List for revocation
    "type": "BitstringStatusListEntry",
    "statusPurpose": "revocation",
    "statusListIndex": "94567",
    "statusListCredential": "https://node.example.org/.well-known/laborforge/status/1"
  },
  "credentialSubject": {
    "id": "did:web:node.example.org",
    "governanceAgents": {                          // the v0 facet, now a claim
      "rolesPresent": ["ethics_oversight", "agent_psychology", "governance_philosophy"],
      "agents": [
        { "id": "did:web:node.example.org:agents:ethicist",
          "roles": ["ethics_oversight", "governance_philosophy"],
          "active": true, "defaultBranch": true,
          "provenance": "https://node.example.org/agents/ethicist/credentials/provenance" }
      ]
    }
  },
  "proof": {
    "type": "DataIntegrityProof",
    "cryptosuite": "eddsa-jcs-2022",              // Ed25519 over RFC 8785 JCS
    "created": "2026-06-15T00:00:00Z",
    "verificationMethod": "did:web:node.example.org#key-1",
    "proofPurpose": "assertionMethod",
    "proofValue": "z…"
  }
}
```

**Why `eddsa-jcs-2022`:** JCS (RFC 8785) canonical JSON + Ed25519 — no JSON-LD
RDF processing, and it's the closest VC cryptosuite to the canonical-JSON
signing we already do. Implementations MUST use a conformant RFC 8785
canonicalizer (not the ad-hoc `json.dumps(sort_keys=…)` from v0) for the proof.

## 6. Agent provenance — in-toto / SLSA inside a VC

The "genuine, unmodified, platform-authored agent" claim is a software-supply-
chain claim, so it uses the in-toto Statement shape (subject + digest +
predicate) wrapped in a VC. **`content_digest` is the in-toto subject digest** —
this is the same Phase-2 digest from the posture work, now standard-shaped.

```jsonc
// Provenance VC (agent tier) — /agents/ethicist/credentials/provenance
{
  "@context": ["https://www.w3.org/ns/credentials/v2", "https://laborforge.io/ns/federation/v1"],
  "type": ["VerifiableCredential", "LaborForgeAgentProvenanceCredential"],
  "issuer": "did:web:laborforge.io",              // the RELEASE ROOT identity (TUF root), not the node
  "credentialSubject": {
    "id": "did:web:node.example.org:agents:ethicist",
    "attestation": {
      "_type": "https://in-toto.io/Statement/v1",
      "subject": [{ "name": "agents/ethicist", "digest": { "sha256": "…" } }],
      "predicateType": "https://laborforge.io/provenance/agent/v1",
      "predicate": {
        "packageId": "ethicist", "version": "1.0.0",
        "capabilities": ["consent.classify_condition", "…"],
        "builder": "did:web:laborforge.io",
        "sourceRepo": "https://github.com/EricLortie/laborforge", "sourceRef": "…"
      }
    }
  },
  "proof": { "type": "DataIntegrityProof", "cryptosuite": "eddsa-jcs-2022",
             "verificationMethod": "did:web:laborforge.io#root-1", "proofPurpose": "assertionMethod", "proofValue": "z…" }
}
```

Two issuers compose, as before but now standard:
- **Provenance VC** issued by the **release root DID** (`did:web:laborforge.io`)
  → "this is the genuine canonical agent." (TUF root of trust.)
- **Posture/operating-state VCs** issued by the **node DID** → "this node runs
  it, here, now." Bound to the node's Instance Card identity.

## 7. Trust & key model (secure + scalable)

- **Root of trust = TUF mental model.** The release root key signs canonical
  agent provenance (targets). Launch: single root key held off-box (release
  secret), `validUntil` expiry, rotation via published DID-doc key change,
  revocation via Bitstring Status List. Stretch: threshold signing + delegated
  roles + a Sigstore/Rekor-style transparency log so a malicious re-sign is
  publicly detectable.
- **Node key** = the per-install Instance DID key (signs node-issued VCs).
- **Composable trust (labeler model).** Because issuer is a DID, a verifier
  maintains a set of trusted issuer DIDs with weights and folds verified VCs
  into `FederatedPeer.reputation_score` / `trust_level`. Self-issued VCs carry
  less weight than root- or auditor-issued ones — the verifier decides.
- **Revocation** = Bitstring Status List VCs per issuer; `credentialStatus`
  links each VC to its list. Compromised agent/key/attestation → flip a bit.
- **Scale.** Ed25519 is cheap; VCs are short-lived + cacheable; DID docs and
  status lists are static + CDN-friendly; directories paginate; peers re-verify
  only on `validUntil` expiry or status change.

## 8. Discovery — `.well-known/` map (RFC 8615)

| Path | Returns | Standard |
|---|---|---|
| `/.well-known/did.json` | instance DID document | did:web |
| `/.well-known/nodeinfo` → versioned doc | instance self-description | NodeInfo 2.1 |
| `/.well-known/laborforge/posture` | instance Posture VC | this spec |
| `/.well-known/laborforge/agents` | paginated agent directory (DIDs + card URLs) | this spec |
| `/.well-known/laborforge/status/{n}` | Bitstring Status List VC | Bitstring Status List |
| `/agents/{slug}/did.json` | agent DID document | did:web |
| `/.well-known/agent.json` (+ per-agent cards) | A2A Agent Card(s) | A2A |
| `/agents/{slug}/credentials/{type}` | agent VCs (provenance, operating-state) | this spec |

Native API aliases (`/api/public/instance`, `/api/public/posture`) remain for
back-compat and redirect to / are mirrored by the well-known paths.

## 9. Versioning & extensibility

- New attestation kinds = new VC `type` + a term in the `laborforge/v1`
  `@context`. Unknown types are ignored by older verifiers (forward-compatible).
- The `laborforge/v1` JSON-LD context is itself published and versioned; bump to
  `/v2` only for breaking changes.
- Facet → credential-type mapping is recorded in this spec's registry section so
  the vocabulary is governed, not ad hoc.

## 10. Security considerations

- did:web trusts DNS+TLS for the host→key binding (known did:web limitation);
  the release root mitigates this for provenance (root key ≠ host key). Consider
  `did:webvh` / `did:web` + transparency log post-launch for stronger binding.
- VC `validUntil` MUST be short (days) so a stale-but-signed posture can't be
  replayed indefinitely; verifiers MUST reject expired VCs and check status.
- Live-state claims (`active`) remain node-asserted; provenance is root-verified.
- Key custody: release root private key never on prod VMs / repo / api_keys.yaml
  (see the trust-model lock-list in FEDERATION_POSTURE_ATTESTATION.md).

## 11. Migration from v0 (shipped)

The shipped posture work (#931/#933/#934) is v0 (native signed JSON, per-env
key). v1 changes:
1. Wrap the posture document in the VC 2.0 envelope (issuer = instance did:web,
   `eddsa-jcs-2022` proof).
2. Publish the instance DID doc + NodeInfo at `.well-known/`.
3. Express each governance agent as a did:web identity with an A2A card +
   provenance VC (provenance issued by the release root, per the locked model B).
4. Replace the ad-hoc canonical JSON with RFC 8785 JCS for proofs.
Back-compat: keep `/api/public/posture` emitting the v0 doc through one release,
with `posture_url` also advertising the v1 well-known endpoint.

## 12. Implementation roadmap (phased PRs)

1. **Context + DID + discovery:** publish the `laborforge/v1` JSON-LD context,
   the instance `did:web` doc, NodeInfo 2.1, and the `.well-known/` map.
2. **Posture-as-VC:** migrate the posture document to a `LaborForgePostureCredential`
   VC (`eddsa-jcs-2022`); keep v0 alias.
3. **Agent tier:** per-agent did:web docs + A2A Agent Cards + agent directory.
4. **Provenance-as-VC:** agent Provenance VCs issued by the release root
   (lands with the model-B root-key provisioning + `content_digest`).
5. **Status + composability:** Bitstring Status List endpoints; receiver-side
   trusted-issuer set folding VCs into reputation.
6. **Individual tier (lean):** user did:web + Role VC.
7. **Stretch:** transparency log, threshold/delegated root, `did:webvh`,
   portable/credible-exit identity.

## 13. Key provisioning (model-B operator step)

The release root key is provisioned with the CLI: **`lf package_provision_root_key`**
generates the keypair host-side, pins the public root at
`keys/manifest_root_public.pem`, and escrows the private half in a secret
backend (local file for dev; **GCP Secret Manager** for prod, optionally pinned
to a Canadian region). It is built on a reusable secret-backend system
(`cli/internal/secrets/`) intended for other platform secrets too. Full runbook,
backend table, and the remaining `lf reset` verify-only-in-prod guard:
[KEY_PROVISIONING.md](KEY_PROVISIONING.md).
