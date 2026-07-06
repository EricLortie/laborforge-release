# Key & Secret Provisioning

**Status:** shipped (CLI). First consumer: the federation manifest **release
root** signing key (trust model B). Designed to be reused for other platform
secrets.
**Code:** `cli/internal/secrets/` (backend system), `cli/internal/tools/packages/root_key.go` (`package_provision_root_key`).
**Related:** [FEDERATION_IDENTITY_STANDARD.md](FEDERATION_IDENTITY_STANDARD.md) · [FEDERATION_POSTURE_ATTESTATION.md](FEDERATION_POSTURE_ATTESTATION.md) · [CREDENTIAL_ARCHITECTURE.md](CREDENTIAL_ARCHITECTURE.md)

## Why this exists

Federation provenance ("genuine canonical agent") is only meaningful if the
manifest signing key is a **stable platform identity** whose private half lives
**off-box** — never committed, never a plaintext file on a prod VM. Until now
the CLI only had `package_generate_keys`, which mints a *per-environment* key
into `keys/` in the dev container (model A). This adds a managed **release
root** (model B) with a custody story, plus a small, reusable backend
abstraction so future secrets get the same treatment instead of ad-hoc handling.

## The backend system (`cli/internal/secrets`)

```go
type Backend interface {
    Kind() string
    Put(name string, value []byte) (ref string, err error)
    Get(name string) ([]byte, error)
    Exists(name string) (bool, error)
}
```

| Backend | Use | Notes |
|---|---|---|
| `LocalFileBackend` | dev, release machine | 0600 files under a directory |
| `GCPSecretManagerBackend` | **prod** | escrowed in GCP Secret Manager, IAM-gated; optional `Region` → user-managed replication for **data residency** (e.g. `northamerica-northeast1` for the Canadian-sovereignty objective) |

`secrets.New(Config{Kind, Dir, Project, Region})` selects one. The gcloud
invocation is injectable (`GCloudRunner`), so the GCP backend is unit-tested
without a live project. **Extending it** for another secret = call
`secrets.New(...)` + `Put/Get`; add a backend by implementing the interface.

## The command — `package_provision_root_key`

Generates an Ed25519 keypair **host-side in Go** (no running stack required;
PEM forms — PKCS8 private, PKIX public — and the `sha256(pub)[:16]` fingerprint
are byte-for-byte compatible with the Python `ManifestSigner`/`Verifier`, verified
in tests). Then:

1. writes the **public** half to `keys/manifest_root_public.pem` — the pinned
   root the federation verifier prefers (commit it / ship it to every node);
2. stores the **private** half in the chosen backend (local → `keys/manifest_private.pem`
   so `package_sign_all` signs with it; gcp → Secret Manager, escrowed).

Params: `backend` (`local`|`gcp`), `project`, `region`, `keys_dir`, `secret_name`, `force` (rotate). Refuses to overwrite an existing pinned root without `force`.

## Runbook — provisioning the release root for launch (model B)

```
# 1. Provision (prod: escrow the private key in GCP Secret Manager, Canada region)
lf  → package_provision_root_key  backend=gcp  project=<lf-prod>  region=northamerica-northeast1

#    (dev / release machine alternative: backend=local)

# 2. Sign the canonical bundle with the root key
#    - local backend: keys/manifest_private.pem is in place → run package_sign_all
#    - gcp backend: fetch the private key from Secret Manager at release time,
#      sign, and DO NOT persist it to disk or any VM
lf  → package_sign_all

# 3. Ship keys/manifest_root_public.pem to every node (commit / bake into the image)

# 4. Verify: posture / provenance verification now reports root_pinned=true
```

Rotation: re-run with `force=true` (gcp adds a new secret version), re-sign, re-ship the public root.

## Tie-ins

- **Verifier:** `modules/federation/posture/verifier.py` and the VC verifiers already prefer `keys/manifest_root_public.pem` over the per-env key, reporting `root_pinned` accordingly — so the moment the root public is pinned, federation verification upgrades from integrity-only to canonical authenticity. No code change needed.
- **Signing:** `package_sign_all` (Python `ManifestSigner`) signs with `keys/manifest_private.pem`; the local backend places the root key there.
- **`lf reset` must be verify-only in prod (REMAINING):** `reset.go`'s `ensurePackagesSigned` auto-generates + re-signs if the private key is absent. In prod that would mint a throwaway key and re-sign over the root signatures, breaking `root_pinned`. Gate generation/re-signing to dev (`get_current_environment()`); prod ships the pre-signed bundle + public root and hard-fails if a manifest doesn't verify. This guard is the one remaining piece (it touches a critical reset path; do it as a focused, separately-verified change).

## Security

- The private key is **never committed** (`keys/manifest_private.pem` is `.gitignore`d) and, with the gcp backend, **never written to a VM disk** — it lives in Secret Manager, IAM-gated, optionally region-pinned.
- This is effectively a **code-signing key**; treat custody accordingly (least-privilege IAM, audit access, rotation policy). It is a distinct trust domain from `APP_SECRET` / `AUTH_SECRET` / `INTERNAL_SERVICE_JWT_SECRET` (see [SECURITY.md](../../SECURITY.md) / [CREDENTIAL_ARCHITECTURE.md](CREDENTIAL_ARCHITECTURE.md)).

## Tests

`cli/internal/secrets/*_test.go` (local roundtrip; GCP create-then-version with a fake gcloud runner asserting the Canadian-region replication) and `cli/internal/tools/packages/root_key_test.go` (keygen correctness, keypair match, local provisioning + force-rotation). Cross-language interop (Go-generated key → Python signer/verifier, matching fingerprints) is confirmed manually via the container Python.
