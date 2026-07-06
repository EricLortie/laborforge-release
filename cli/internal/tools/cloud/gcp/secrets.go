package gcp

import (
	"crypto/rand"
	"encoding/base64"
	"fmt"
	"os"
	"strings"

	"github.com/laborforge/cli/internal/tools"
)

// ProductionSecretsConfigureTool configures required production secrets on a remote VM
type ProductionSecretsConfigureTool struct{}

func (t *ProductionSecretsConfigureTool) Name() string {
	return "gcp_configure_secrets"
}

func (t *ProductionSecretsConfigureTool) Description() string {
	return `Configure required production secrets on a GCP VM instance.
Sets INTERNAL_SERVICE_JWT_SECRET, REDIS_PASSWORD, FLOWER_BASIC_AUTH,
POSTGRES_PASSWORD, LABORFORGE_APP_PASSWORD, LABORFORGE_ADMIN_PASSWORD
in docker/.env. Can auto-generate secure random values or use provided values.

On an existing volume, also runs ALTER ROLE against Postgres so the database
role passwords stay in sync with docker/.env — this makes rotation safe
without requiring a volume wipe.`
}

func (t *ProductionSecretsConfigureTool) Parameters() map[string]any {
	return map[string]any{
		"type": "object",
		"properties": map[string]any{
			"project_id": map[string]any{
				"type":        "string",
				"description": "GCP Project ID",
			},
			"zone": map[string]any{
				"type":        "string",
				"description": "GCP zone (e.g., us-central1-a)",
			},
			"instance_name": map[string]any{
				"type":        "string",
				"description": "VM instance name",
			},
			"jwt_secret": map[string]any{
				"type":        "string",
				"description": "INTERNAL_SERVICE_JWT_SECRET value (leave empty to auto-generate)",
			},
			"redis_password": map[string]any{
				"type":        "string",
				"description": "REDIS_PASSWORD value (leave empty to auto-generate)",
			},
			"flower_user": map[string]any{
				"type":        "string",
				"description": "Flower admin username (default: admin)",
				"default":     "admin",
			},
			"flower_password": map[string]any{
				"type":        "string",
				"description": "Flower admin password (leave empty to auto-generate)",
			},
			"postgres_password": map[string]any{
				"type":        "string",
				"description": "POSTGRES_PASSWORD bootstrap superuser password (leave empty to auto-generate)",
			},
			"app_password": map[string]any{
				"type":        "string",
				"description": "LABORFORGE_APP_PASSWORD — DB role used by API + MCP servers (RLS-enforced). Leave empty to auto-generate.",
			},
			"admin_password": map[string]any{
				"type":        "string",
				"description": "LABORFORGE_ADMIN_PASSWORD — DB role used by migrations/seeders/purges (BYPASSRLS). Leave empty to auto-generate.",
			},
			"rotate_db_passwords": map[string]any{
				"type":        "boolean",
				"description": "If an existing Postgres volume is present, run ALTER ROLE so the on-disk role passwords match the new values in docker/.env. Default: true.",
				"default":     true,
			},
			"restart_containers": map[string]any{
				"type":        "boolean",
				"description": "Restart containers after configuration (default: true)",
				"default":     true,
			},
		},
		"required": []string{"project_id", "zone", "instance_name"},
	}
}

func (t *ProductionSecretsConfigureTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category:       tools.CategoryCloud,
		RequiresDocker: true,
	}
}

// generateSecureToken generates a cryptographically secure random token
func generateSecureToken(length int) (string, error) {
	bytes := make([]byte, length)
	if _, err := rand.Read(bytes); err != nil {
		return "", err
	}
	return base64.URLEncoding.EncodeToString(bytes)[:length], nil
}

func (t *ProductionSecretsConfigureTool) Execute(args map[string]any) (*tools.Result, error) {
	projectID := getStringArg(args, "project_id", "")
	zone := getStringArg(args, "zone", "")
	instanceName := getStringArg(args, "instance_name", "")
	jwtSecret := getStringArg(args, "jwt_secret", "")
	redisPassword := getStringArg(args, "redis_password", "")
	flowerUser := getStringArg(args, "flower_user", "admin")
	flowerPassword := getStringArg(args, "flower_password", "")
	postgresPassword := getStringArg(args, "postgres_password", "")
	appPassword := getStringArg(args, "app_password", "")
	adminPassword := getStringArg(args, "admin_password", "")
	rotateDBPasswords := getBoolArg(args, "rotate_db_passwords", true)
	restartContainers := getBoolArg(args, "restart_containers", true)

	if projectID == "" || zone == "" || instanceName == "" {
		return &tools.Result{
			Success: false,
			Error:   "project_id, zone, and instance_name are required",
		}, nil
	}

	gcloudDir, err := DefaultGCloudConfigDir()
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   "GCloud credentials not found. Run 'gcloud auth login' first.",
		}, nil
	}

	// Auto-generate secrets if not provided
	if jwtSecret == "" {
		jwtSecret, err = generateSecureToken(43) // URL-safe base64, 32 bytes = 43 chars
		if err != nil {
			return &tools.Result{
				Success: false,
				Error:   fmt.Sprintf("Failed to generate JWT secret: %v", err),
			}, nil
		}
	}

	if redisPassword == "" {
		redisPassword, err = generateSecureToken(32)
		if err != nil {
			return &tools.Result{
				Success: false,
				Error:   fmt.Sprintf("Failed to generate Redis password: %v", err),
			}, nil
		}
	}

	if flowerPassword == "" {
		flowerPassword, err = generateSecureToken(24)
		if err != nil {
			return &tools.Result{
				Success: false,
				Error:   fmt.Sprintf("Failed to generate Flower password: %v", err),
			}, nil
		}
	}

	// Database passwords — 32 chars to match REDIS_PASSWORD strength.
	if postgresPassword == "" {
		postgresPassword, err = generateSecureToken(32)
		if err != nil {
			return &tools.Result{
				Success: false,
				Error:   fmt.Sprintf("Failed to generate Postgres password: %v", err),
			}, nil
		}
	}
	if appPassword == "" {
		appPassword, err = generateSecureToken(32)
		if err != nil {
			return &tools.Result{
				Success: false,
				Error:   fmt.Sprintf("Failed to generate LABORFORGE_APP_PASSWORD: %v", err),
			}, nil
		}
	}
	if adminPassword == "" {
		adminPassword, err = generateSecureToken(32)
		if err != nil {
			return &tools.Result{
				Success: false,
				Error:   fmt.Sprintf("Failed to generate LABORFORGE_ADMIN_PASSWORD: %v", err),
			}, nil
		}
	}

	// APP_SECRET is the master encryption-at-rest KDF input and MUST be a
	// distinct trust domain from every JWT signing key — previously this tool
	// reused the internal JWT secret as APP_SECRET, which collapsed the two
	// domains (see docs/architecture/CREDENTIAL_ARCHITECTURE.md).
	appSecret, err := generateSecureToken(43)
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   fmt.Sprintf("Failed to generate APP_SECRET: %v", err),
		}, nil
	}

	// AUTH_SECRET signs user JWTs — its own trust domain. The prod compose
	// derives REFRESH_SECRET / OAUTH2_CLIENT_SECRET / GUEST_SESSION_SECRET_KEY
	// from it by default.
	authSecret, err := generateSecureToken(43)
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   fmt.Sprintf("Failed to generate AUTH_SECRET: %v", err),
		}, nil
	}

	// Ops-runner shared secret guards docker-socket-level operations; the
	// runner refuses to serve behind anything shorter than 32 chars.
	opsRunnerSecret, err := generateSecureToken(43)
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   fmt.Sprintf("Failed to generate CLOUD_OPS_RUNNER_SHARED_SECRET: %v", err),
		}, nil
	}

	flowerBasicAuth := fmt.Sprintf("%s:%s", flowerUser, flowerPassword)

	projectRoot, _ := os.Getwd()

	var sb strings.Builder
	sb.WriteString("Production Secrets Configuration\n")
	sb.WriteString(strings.Repeat("=", 50) + "\n\n")
	sb.WriteString(fmt.Sprintf("Instance: %s\n", instanceName))
	sb.WriteString(fmt.Sprintf("Project: %s\n", projectID))
	sb.WriteString(fmt.Sprintf("Zone: %s\n\n", zone))

	// Build the configuration script
	// Use printf to avoid issues with special characters in passwords
	configScript := fmt.Sprintf(`
set -euo pipefail
cd /opt/laborforge

echo "Configuring production secrets..."

# Function to set or update env var
set_env_var() {
    local key="$1"
    local value="$2"
    if grep -q "^${key}=" docker/.env 2>/dev/null; then
        # Use a different delimiter for sed to avoid issues with special chars
        sed -i "s|^${key}=.*|${key}=${value}|" docker/.env
    else
        echo "${key}=${value}" >> docker/.env
    fi
}

# Set INTERNAL_SERVICE_JWT_SECRET
set_env_var "INTERNAL_SERVICE_JWT_SECRET" "%s"
echo "[OK] INTERNAL_SERVICE_JWT_SECRET configured"

# Set REDIS_PASSWORD
set_env_var "REDIS_PASSWORD" "%s"
echo "[OK] REDIS_PASSWORD configured"

# Set FLOWER_BASIC_AUTH
set_env_var "FLOWER_BASIC_AUTH" "%s"
echo "[OK] FLOWER_BASIC_AUTH configured"

# Set APP_SECRET only if not already set — rotating it would orphan every
# value encrypted at rest. Dedicated secret, distinct from all JWT keys.
if ! grep -q "^APP_SECRET=" docker/.env 2>/dev/null || grep -q "^APP_SECRET=$" docker/.env 2>/dev/null; then
    set_env_var "APP_SECRET" "%s"
    echo "[OK] APP_SECRET configured"
fi

# Set AUTH_SECRET — user JWT signing key (REFRESH/OAUTH2/GUEST default to it
# in compose). Rotation invalidates active sessions, which is the intended
# behavior of a deliberate secret rotation.
set_env_var "AUTH_SECRET" "%s"
echo "[OK] AUTH_SECRET configured"

# Set CLOUD_OPS_RUNNER_SHARED_SECRET — auth for the docker-socket ops sidecar.
set_env_var "CLOUD_OPS_RUNNER_SHARED_SECRET" "%s"
echo "[OK] CLOUD_OPS_RUNNER_SHARED_SECRET configured"

# Set POSTGRES_PASSWORD — bootstrap superuser password for Postgres.
# Used by docker/initdb/01-rls-roles.sh to CREATE the app + admin roles
# on fresh volumes.
set_env_var "POSTGRES_PASSWORD" "%s"
echo "[OK] POSTGRES_PASSWORD configured"

# Set PGVECTOR_PASSWORD — the pgvector connection uses PGVECTOR_USER
# (default: postgres), so this MUST equal the superuser password, not a
# fresh secret, or vector queries fail auth.
set_env_var "PGVECTOR_PASSWORD" "%s"
echo "[OK] PGVECTOR_PASSWORD configured (matches POSTGRES_PASSWORD)"

# Set LABORFORGE_APP_PASSWORD — DB role used by the API + MCP servers +
# Celery workers at runtime. No BYPASSRLS, so row-level security policies
# defined by migrations actually apply — this is the tenant isolation layer.
set_env_var "LABORFORGE_APP_PASSWORD" "%s"
echo "[OK] LABORFORGE_APP_PASSWORD configured"

# Set LABORFORGE_ADMIN_PASSWORD — DB role used by alembic migrations,
# seeders, GDPR purges, cross-tenant reconciliation. Has BYPASSRLS.
set_env_var "LABORFORGE_ADMIN_PASSWORD" "%s"
echo "[OK] LABORFORGE_ADMIN_PASSWORD configured"

echo ""
echo "All production secrets configured successfully!"
`, jwtSecret, redisPassword, flowerBasicAuth, appSecret, authSecret, opsRunnerSecret, postgresPassword, postgresPassword, appPassword, adminPassword)

	sb.WriteString("Applying configuration via SSH...\n")

	result, err := runSSHCommand(projectRoot, gcloudDir, projectID, zone, instanceName, configScript, 60)
	if err != nil {
		return &tools.Result{
			Success: false,
			Message: sb.String(),
			Error:   fmt.Sprintf("Failed to configure secrets: %v", err),
		}, nil
	}

	if result.ExitCode != 0 {
		return &tools.Result{
			Success: false,
			Message: sb.String(),
			Error:   fmt.Sprintf("Configuration failed: %s", result.Stderr),
		}, nil
	}

	sb.WriteString(result.Stdout)
	sb.WriteString("\n")

	// Rotate in-DB role passwords to match the new docker/.env values. This is
	// required whenever the Postgres volume already exists — the initdb script
	// in docker-entrypoint-initdb.d only runs on a FRESH volume, so changing
	// env vars on an existing cluster updates docker/.env but NOT the actual
	// pg_authid password hashes. Without this step, rotation breaks auth.
	//
	// We connect as the postgres superuser (already running in the container),
	// issue ALTER ROLE with the new passwords, and then the container restart
	// below picks up the matching values from docker/.env via compose.
	//
	// This is a no-op on fresh volumes (the ALTERs just re-assert the password
	// the init script already set), which is safe.
	if rotateDBPasswords {
		sb.WriteString("Rotating in-DB role passwords (ALTER ROLE)...\n")
		rotateScript := fmt.Sprintf(`
set -euo pipefail
cd /opt/laborforge

# Only run when the postgres container is already up; the rotation has no
# point if the DB hasn't been initialized yet.
if ! docker compose -f docker/docker-compose.yml ps postgres --status running 2>/dev/null | grep -q postgres; then
    echo "[SKIP] postgres container not running; ALTER ROLE will run on next startup via initdb"
    exit 0
fi

# Use the bootstrap postgres role to update the three passwords.  We read the
# superuser password from docker/.env to avoid embedding it in this script.
PGPASS="$(grep ^POSTGRES_PASSWORD= docker/.env | cut -d= -f2-)"
export PGPASSWORD="$PGPASS"

docker compose -f docker/docker-compose.yml exec -T postgres \
    psql -U postgres -d "${POSTGRES_DB:-app_db}" -v ON_ERROR_STOP=1 <<EOSQL
ALTER ROLE postgres WITH PASSWORD '%s';
DO \$\$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'laborforge_app') THEN
        ALTER ROLE laborforge_app WITH PASSWORD '%s';
    END IF;
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'laborforge_admin') THEN
        ALTER ROLE laborforge_admin WITH PASSWORD '%s';
    END IF;
END
\$\$;
EOSQL

echo "[OK] in-DB role passwords synced with docker/.env"
`, postgresPassword, appPassword, adminPassword)

		rotateResult, rotateErr := runSSHCommand(
			projectRoot, gcloudDir, projectID, zone, instanceName, rotateScript, 60,
		)
		if rotateErr != nil || (rotateResult != nil && rotateResult.ExitCode != 0) {
			sb.WriteString("Warning: ALTER ROLE step did not complete. Containers may fail to authenticate after restart.\n")
			if rotateResult != nil && rotateResult.Stderr != "" {
				sb.WriteString(fmt.Sprintf("Error: %s\n", rotateResult.Stderr))
			}
			sb.WriteString("If the Postgres volume is fresh, this is fine — the initdb script will create roles with the matching passwords on first boot.\n")
		} else if rotateResult != nil {
			sb.WriteString(rotateResult.Stdout)
		}
		sb.WriteString("\n")
	}

	// Restart containers if requested
	if restartContainers {
		sb.WriteString("Restarting containers with new configuration...\n")
		restartResult, err := runSSHCommand(projectRoot, gcloudDir, projectID, zone, instanceName,
			"cd /opt/laborforge && docker compose -f docker/docker-compose.yml down && docker compose -f docker/docker-compose.yml up -d", 300)
		if err != nil || restartResult.ExitCode != 0 {
			sb.WriteString("Warning: Container restart may have failed. Check manually.\n")
			if restartResult != nil {
				sb.WriteString(fmt.Sprintf("Error: %s\n", restartResult.Stderr))
			}
		} else {
			sb.WriteString("Containers restarted successfully.\n")
		}
	}

	sb.WriteString("\n")
	sb.WriteString(strings.Repeat("=", 50) + "\n")
	sb.WriteString("IMPORTANT: Credentials are stored on the VM.\n")
	sb.WriteString(strings.Repeat("=", 50) + "\n\n")
	sb.WriteString(fmt.Sprintf("Flower URL: http://%s/flower\n", instanceName))
	sb.WriteString(fmt.Sprintf("Flower User: %s\n", flowerUser))
	sb.WriteString("Flower Password: [configured — retrieve from VM if needed: grep FLOWER_BASIC_AUTH docker/.env]\n")
	sb.WriteString("\n")
	sb.WriteString("Database credentials (also in docker/.env on the VM):\n")
	sb.WriteString("  - POSTGRES_PASSWORD         [bootstrap superuser]\n")
	sb.WriteString("  - LABORFORGE_APP_PASSWORD   [RLS-enforced app role]\n")
	sb.WriteString("  - LABORFORGE_ADMIN_PASSWORD [BYPASSRLS admin role — migrations, purges, cross-tenant jobs]\n")
	sb.WriteString("\n(JWT secret and Redis password are in docker/.env on the VM)\n")

	return &tools.Result{
		Success: true,
		Message: sb.String(),
		Data: map[string]any{
			"instance_name":        instanceName,
			"flower_url":           fmt.Sprintf("http://%s/flower", instanceName),
			"flower_user":          flowerUser,
			"secrets_stored":       true,
			"db_roles_configured":  []string{"postgres", "laborforge_app", "laborforge_admin"},
			"db_passwords_rotated": rotateDBPasswords,
		},
	}, nil
}

// ProductionSecretsVerifyTool verifies that production secrets are properly configured
type ProductionSecretsVerifyTool struct{}

func (t *ProductionSecretsVerifyTool) Name() string {
	return "gcp_verify_secrets"
}

func (t *ProductionSecretsVerifyTool) Description() string {
	return "Verify that required production secrets are configured on a GCP VM instance. Checks docker/.env for INTERNAL_SERVICE_JWT_SECRET, REDIS_PASSWORD, FLOWER_BASIC_AUTH, APP_SECRET, POSTGRES_PASSWORD, LABORFORGE_APP_PASSWORD, and LABORFORGE_ADMIN_PASSWORD."
}

func (t *ProductionSecretsVerifyTool) Parameters() map[string]any {
	return map[string]any{
		"type": "object",
		"properties": map[string]any{
			"project_id": map[string]any{
				"type":        "string",
				"description": "GCP Project ID",
			},
			"zone": map[string]any{
				"type":        "string",
				"description": "GCP zone (e.g., us-central1-a)",
			},
			"instance_name": map[string]any{
				"type":        "string",
				"description": "VM instance name",
			},
		},
		"required": []string{"project_id", "zone", "instance_name"},
	}
}

func (t *ProductionSecretsVerifyTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category:       tools.CategoryCloud,
		RequiresDocker: true,
	}
}

func (t *ProductionSecretsVerifyTool) Execute(args map[string]any) (*tools.Result, error) {
	projectID := getStringArg(args, "project_id", "")
	zone := getStringArg(args, "zone", "")
	instanceName := getStringArg(args, "instance_name", "")

	if projectID == "" || zone == "" || instanceName == "" {
		return &tools.Result{
			Success: false,
			Error:   "project_id, zone, and instance_name are required",
		}, nil
	}

	gcloudDir, err := DefaultGCloudConfigDir()
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   "GCloud credentials not found",
		}, nil
	}

	projectRoot, _ := os.Getwd()

	var sb strings.Builder
	sb.WriteString("Production Secrets Verification\n")
	sb.WriteString(strings.Repeat("=", 50) + "\n\n")

	// Check script - verifies secrets exist and are non-empty
	checkScript := `
set -euo pipefail
cd /opt/laborforge

MISSING=""
WEAK=""

# Check INTERNAL_SERVICE_JWT_SECRET
if grep -q "^INTERNAL_SERVICE_JWT_SECRET=" docker/.env; then
    VALUE=$(grep "^INTERNAL_SERVICE_JWT_SECRET=" docker/.env | cut -d= -f2-)
    if [ -z "$VALUE" ] || [ "$VALUE" = "change-me" ]; then
        WEAK="${WEAK}INTERNAL_SERVICE_JWT_SECRET "
    else
        LEN=${#VALUE}
        if [ $LEN -lt 32 ]; then
            WEAK="${WEAK}INTERNAL_SERVICE_JWT_SECRET(too_short:${LEN}) "
        else
            echo "[OK] INTERNAL_SERVICE_JWT_SECRET: configured (${LEN} chars)"
        fi
    fi
else
    MISSING="${MISSING}INTERNAL_SERVICE_JWT_SECRET "
fi

# Check REDIS_PASSWORD
if grep -q "^REDIS_PASSWORD=" docker/.env; then
    VALUE=$(grep "^REDIS_PASSWORD=" docker/.env | cut -d= -f2-)
    if [ -z "$VALUE" ]; then
        WEAK="${WEAK}REDIS_PASSWORD "
    else
        echo "[OK] REDIS_PASSWORD: configured"
    fi
else
    MISSING="${MISSING}REDIS_PASSWORD "
fi

# Check FLOWER_BASIC_AUTH
if grep -q "^FLOWER_BASIC_AUTH=" docker/.env; then
    VALUE=$(grep "^FLOWER_BASIC_AUTH=" docker/.env | cut -d= -f2-)
    if [ -z "$VALUE" ]; then
        WEAK="${WEAK}FLOWER_BASIC_AUTH "
    else
        echo "[OK] FLOWER_BASIC_AUTH: configured"
    fi
else
    MISSING="${MISSING}FLOWER_BASIC_AUTH "
fi

# Check APP_SECRET
if grep -q "^APP_SECRET=" docker/.env; then
    VALUE=$(grep "^APP_SECRET=" docker/.env | cut -d= -f2-)
    if [ -z "$VALUE" ] || [ "$VALUE" = "change-me" ]; then
        WEAK="${WEAK}APP_SECRET "
    else
        LEN=${#VALUE}
        if [ $LEN -lt 32 ]; then
            WEAK="${WEAK}APP_SECRET(too_short:${LEN}) "
        else
            echo "[OK] APP_SECRET: configured (${LEN} chars)"
        fi
    fi
else
    MISSING="${MISSING}APP_SECRET "
fi

# Check AUTH_SECRET (user JWT signing — required by prod compose with :? guard)
if grep -q "^AUTH_SECRET=" docker/.env; then
    VALUE=$(grep "^AUTH_SECRET=" docker/.env | cut -d= -f2-)
    if [ -z "$VALUE" ] || [ "$VALUE" = "change-me" ]; then
        WEAK="${WEAK}AUTH_SECRET "
    else
        LEN=${#VALUE}
        if [ $LEN -lt 16 ]; then
            WEAK="${WEAK}AUTH_SECRET(too_short:${LEN}) "
        else
            echo "[OK] AUTH_SECRET: configured (${LEN} chars)"
        fi
    fi
else
    MISSING="${MISSING}AUTH_SECRET "
fi

# Check PGVECTOR_PASSWORD (must match POSTGRES_PASSWORD when PGVECTOR_USER=postgres)
if grep -q "^PGVECTOR_PASSWORD=" docker/.env; then
    VALUE=$(grep "^PGVECTOR_PASSWORD=" docker/.env | cut -d= -f2-)
    if [ -z "$VALUE" ]; then
        WEAK="${WEAK}PGVECTOR_PASSWORD "
    else
        echo "[OK] PGVECTOR_PASSWORD: configured"
    fi
else
    MISSING="${MISSING}PGVECTOR_PASSWORD "
fi

# Check CLOUD_OPS_RUNNER_SHARED_SECRET (runner refuses to serve below 32 chars)
if grep -q "^CLOUD_OPS_RUNNER_SHARED_SECRET=" docker/.env; then
    VALUE=$(grep "^CLOUD_OPS_RUNNER_SHARED_SECRET=" docker/.env | cut -d= -f2-)
    if [ -z "$VALUE" ]; then
        WEAK="${WEAK}CLOUD_OPS_RUNNER_SHARED_SECRET "
    else
        LEN=${#VALUE}
        if [ $LEN -lt 32 ]; then
            WEAK="${WEAK}CLOUD_OPS_RUNNER_SHARED_SECRET(too_short:${LEN}) "
        else
            echo "[OK] CLOUD_OPS_RUNNER_SHARED_SECRET: configured (${LEN} chars)"
        fi
    fi
else
    MISSING="${MISSING}CLOUD_OPS_RUNNER_SHARED_SECRET "
fi

# Check POSTGRES_PASSWORD — bootstrap superuser; required for init + rotation.
if grep -q "^POSTGRES_PASSWORD=" docker/.env; then
    VALUE=$(grep "^POSTGRES_PASSWORD=" docker/.env | cut -d= -f2-)
    if [ -z "$VALUE" ] || [ "$VALUE" = "postgres" ] || [ "$VALUE" = "change-me" ]; then
        WEAK="${WEAK}POSTGRES_PASSWORD(default) "
    else
        echo "[OK] POSTGRES_PASSWORD: configured (${#VALUE} chars)"
    fi
else
    MISSING="${MISSING}POSTGRES_PASSWORD "
fi

# Check LABORFORGE_APP_PASSWORD — RLS-enforced app role.
if grep -q "^LABORFORGE_APP_PASSWORD=" docker/.env; then
    VALUE=$(grep "^LABORFORGE_APP_PASSWORD=" docker/.env | cut -d= -f2-)
    if [ -z "$VALUE" ] || [ "$VALUE" = "laborforge_app_dev" ]; then
        WEAK="${WEAK}LABORFORGE_APP_PASSWORD(dev_default) "
    else
        echo "[OK] LABORFORGE_APP_PASSWORD: configured (${#VALUE} chars)"
    fi
else
    MISSING="${MISSING}LABORFORGE_APP_PASSWORD "
fi

# Check LABORFORGE_ADMIN_PASSWORD — BYPASSRLS admin role.
if grep -q "^LABORFORGE_ADMIN_PASSWORD=" docker/.env; then
    VALUE=$(grep "^LABORFORGE_ADMIN_PASSWORD=" docker/.env | cut -d= -f2-)
    if [ -z "$VALUE" ] || [ "$VALUE" = "laborforge_admin_dev" ]; then
        WEAK="${WEAK}LABORFORGE_ADMIN_PASSWORD(dev_default) "
    else
        echo "[OK] LABORFORGE_ADMIN_PASSWORD: configured (${#VALUE} chars)"
    fi
else
    MISSING="${MISSING}LABORFORGE_ADMIN_PASSWORD "
fi

# Check the DB roles actually exist (Postgres side) and that the admin role
# carries BYPASSRLS. Only runs when the postgres container is up; otherwise
# we can't query it — that's reported as SKIPPED, not as MISSING.
if docker compose -f docker/docker-compose.yml ps postgres --status running 2>/dev/null | grep -q postgres; then
    APP_PRESENT=$(docker compose -f docker/docker-compose.yml exec -T postgres \
        psql -U postgres -d "${POSTGRES_DB:-app_db}" -tA \
        -c "SELECT 1 FROM pg_roles WHERE rolname='laborforge_app'" 2>/dev/null | tr -d '[:space:]')
    ADMIN_BYPASS=$(docker compose -f docker/docker-compose.yml exec -T postgres \
        psql -U postgres -d "${POSTGRES_DB:-app_db}" -tA \
        -c "SELECT rolbypassrls FROM pg_roles WHERE rolname='laborforge_admin'" 2>/dev/null | tr -d '[:space:]')
    if [ "$APP_PRESENT" = "1" ]; then
        echo "[OK] DB role laborforge_app exists"
    else
        WEAK="${WEAK}DB_ROLE_laborforge_app_missing "
    fi
    if [ "$ADMIN_BYPASS" = "t" ]; then
        echo "[OK] DB role laborforge_admin exists with BYPASSRLS"
    elif [ "$ADMIN_BYPASS" = "f" ]; then
        WEAK="${WEAK}DB_ROLE_laborforge_admin_lacks_BYPASSRLS "
    else
        WEAK="${WEAK}DB_ROLE_laborforge_admin_missing "
    fi
else
    echo "[SKIP] Postgres container not running; DB role check deferred"
fi

echo ""
if [ -n "$MISSING" ]; then
    echo "MISSING: $MISSING"
fi
if [ -n "$WEAK" ]; then
    echo "WEAK/INVALID: $WEAK"
fi
if [ -z "$MISSING" ] && [ -z "$WEAK" ]; then
    echo "All production secrets are properly configured!"
    exit 0
else
    echo ""
    echo "Run 'gcp_configure_secrets' to fix these issues."
    exit 1
fi
`

	result, err := runSSHCommand(projectRoot, gcloudDir, projectID, zone, instanceName, checkScript, 30)
	if err != nil {
		return &tools.Result{
			Success: false,
			Message: sb.String(),
			Error:   fmt.Sprintf("Failed to verify secrets: %v", err),
		}, nil
	}

	sb.WriteString(result.Stdout)
	if result.Stderr != "" {
		sb.WriteString("\nStderr: " + result.Stderr)
	}

	return &tools.Result{
		Success: result.ExitCode == 0,
		Message: sb.String(),
		Data: map[string]any{
			"instance_name": instanceName,
			"all_valid":     result.ExitCode == 0,
		},
	}, nil
}

func init() {
	tools.Register(&ProductionSecretsConfigureTool{})
	tools.Register(&ProductionSecretsVerifyTool{})
}
