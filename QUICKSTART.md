# LaborForge Quick Start

> **Reality check (please read first).** The one-click installers below are the
> *goal*. In practice, every fresh-clone bring-up so far has needed a hands-on
> fix — a **different** one each time (the most recent: Windows checkouts with
> CRLF line endings silently break the database setup). If a step fails, you are
> not doing it wrong; the smooth path is still being hardened. The honest,
> up-to-date log of what actually breaks and how to get past it — for both humans
> and the coding agents people use to set this up — is
> [docs/plans/FRESH_INSTALL_TEST_ROADMAP.md](docs/plans/FRESH_INSTALL_TEST_ROADMAP.md),
> and a short orientation lives at the top of [CLAUDE.md](CLAUDE.md)
> ("First-Run Reality"). The **LaborForge Console** ([`cli/desktop/README.md`](cli/desktop/README.md))
> — the intended double-click operator shell — is now a **functional beta** that can drive the
> install (Docker bootstrap → reset → smoke), but it is not yet CI-built or clean-VM validated,
> so use the `lf` CLI below for the supported path.

## One-Click Installation

> **LaborForge Console** (`wails build` in `cli/desktop/` → `LaborForge.exe`) is the
> intended long-term double-click path — an operator shell that installs Docker, runs
> the stack, and opens the site. It is a **functional beta** (drives bootstrap → reset →
> smoke) but not yet CI-built or clean-VM validated; the scripts below drive the `lf` CLI,
> the supported path today. See [`cli/desktop/README.md`](cli/desktop/README.md).

### Windows
Double-click **`WINDOWS_CLICK_TO_INSTALL.bat`**

Or run in PowerShell:
```powershell
.\WINDOWS_CLICK_TO_INSTALL.ps1
```

### Mac/Linux
```bash
chmod +x MAC_LINUX_RUN_TO_INSTALL.sh
./MAC_LINUX_RUN_TO_INSTALL.sh
```

## What Happens

1. **Prerequisite Check** - Verifies Docker is installed and running
2. **CLI Build** - Builds the Go CLI to `cli/laborforge[.exe]` (requires Go 1.24+)
3. **Interactive Installer** - Launches chat-driven setup

## After Installation

### Quick Launch
- **Windows:** Double-click `WINDOWS_LAUNCH_LABORFORGE.bat`
- **Mac/Linux:** `./cli/laborforge`

### Common Commands
```bash
# Interactive mode (chat-driven)
laborforge

# Check status
laborforge status

# Start/stop services
laborforge start
laborforge stop

# View logs
laborforge logs
laborforge logs api -f

# Health check
laborforge health
laborforge doctor
```

## Installation Bundles

| Bundle | Description | Use Case |
|--------|-------------|----------|
| **minimal** | Admin ecosystem only | Development, testing |
| **standard** | All platform ecosystems | Production, demos |
| **full** | Everything + integrations | Enterprise, full features |

## Example Chat Session

```
> What bundles are available?

Available bundles:

• Minimal
  Just the admin ecosystem - bare minimum for platform operation
  Ecosystems: admin

• Standard (default)
  Default installation with all platform ecosystems
  Ecosystems: admin, laborforge, the-lofts

• Full
  Everything including all integrations
  Ecosystems: admin, laborforge, the-lofts
  Integrations: openclaw, elevenlabs, federation

> Install with the standard bundle

⚡ Running docker_compose_up
  ✓ Success

⚡ Running db_migrate
  ✓ Success

⚡ Running db_seed
  ✓ Success

Installation complete!

  URL:   http://localhost:17003
  API:   http://localhost:17000

  Sign in (local dev — there is no password login):
    • "Superadmin access" button in the LaborForge Console (dev-only bypass)
    • Magic link: request it on the sign-in page, then open the email
      in Mailpit at http://localhost:17026
```

## Troubleshooting

### Docker not running
```
[!] Docker is installed but not running
```
→ Start Docker Desktop and try again

### Build fails
```
[X] Build failed
```
→ Install Go from https://go.dev/dl/ and try again

### Port conflicts
```
Error: port 17003 already in use
```
→ Stop other services using the published host ports: 17003 (web), 17000 (API),
  17432 (Postgres), 17379 (Redis). (Containers use 3000/8000/5432/6379
  internally; the dev stack publishes them on the 17xxx range to avoid
  conflicts.)

## Next Steps

After installation:
1. Open http://localhost:17003
2. Sign in. **There is no password login** — the seeded superuser
   (`admin@example.org`) intentionally has a blank password. On a local dev
   stack, use either:
   - **Superadmin access** button in the LaborForge Console (desktop app) — a
     dev-only auth bypass, auto-enabled on local dev resets; or
   - **Magic link** — enter your email on the sign-in page, then open the
     email in the Mailpit inbox at http://localhost:17026 (the dev stack ships
     Mailpit, and the link points at your local stack).

   No login is needed for anonymous guest chat with public agents at
   `/discover/agents/<slug>`.
3. Ask the Admin Agent how to get started!

## Security and credentials

Before deploying outside local development:

- Read [`SECURITY.md`](SECURITY.md) — threat model and the dev-vs-prod
  contract. **Never run the dev compose against tenant data**;
  dev-default secrets are publicly known by design.
- Review [`docs/architecture/CREDENTIAL_ARCHITECTURE.md`](docs/architecture/CREDENTIAL_ARCHITECTURE.md)
  — how secrets, API keys, and signing keys flow through the
  platform; which containers hold which keys; how to add or rotate
  a secret.
- Use [`docker/env.template`](docker/env.template) — every env var
  the platform reads, with inline guidance on what each protects.

## More Information

- Full documentation: `CLAUDE.md`
- Python launcher (advanced): `python installer/launcher.py`
- Architecture: `docs/architecture/`
