# VM Provisioning System

## Overview

Extend the Go CLI to provision VMs on-demand that automatically connect back to LaborForge for computer control. This enables agents to spin up isolated environments for:

- Sandboxed code execution
- Browser-based research
- Testing and CI/CD
- Sensitive operations requiring isolation
- Multi-agent collaboration workspaces

## Architecture

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                              LaborForge Platform                            │
├─────────────────────────────────────────────────────────────────────────────┤
│  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐    │
│  │ VM Provision │  │   Computer   │  │    Guard     │  │   Workflow   │    │
│  │   Service    │  │   Control    │  │  Oversight   │  │   Engine     │    │
│  └──────┬───────┘  └──────┬───────┘  └──────┬───────┘  └──────┬───────┘    │
│         │                 │                 │                 │            │
│         └─────────────────┴─────────────────┴─────────────────┘            │
│                                     │                                       │
│                              ┌──────▼──────┐                               │
│                              │  Celery     │                               │
│                              │  Task Queue │                               │
│                              └──────┬──────┘                               │
└─────────────────────────────────────┼───────────────────────────────────────┘
                                      │
                    ┌─────────────────┼─────────────────┐
                    │                 │                 │
              ┌─────▼─────┐    ┌──────▼──────┐   ┌─────▼─────┐
              │   Local   │    │    Cloud    │   │ Container │
              │  (QEMU)   │    │  (GCP/AWS)  │   │ (Docker)  │
              └─────┬─────┘    └──────┬──────┘   └─────┬─────┘
                    │                 │                 │
              ┌─────▼─────┐    ┌──────▼──────┐   ┌─────▼─────┐
              │    VM     │    │     VM      │   │ Container │
              │ + LF CLI  │    │  + LF CLI   │   │ + LF CLI  │
              └───────────┘    └─────────────┘   └───────────┘
                    │                 │                 │
                    └─────────────────┴─────────────────┘
                                      │
                              ┌───────▼───────┐
                              │  Auto-Connect │
                              │  to Platform  │
                              └───────────────┘
```

## Design Principles

1. **Provider Abstraction** - Same VM interface whether local QEMU, GCP, AWS, or Docker
2. **Template System** - Pre-configured images for common use cases
3. **Auto-Bootstrap** - VMs automatically install CLI and connect back
4. **Lifecycle Hooks** - Integration with workflows and agent tasks
5. **Cost Awareness** - Budget limits, auto-shutdown, usage tracking
6. **Security First** - Isolated networking, credential injection, audit logging

---

## Phase 1: Core Infrastructure

### 1.1 VM Provider Interface Extension

Extend existing `CloudProvider` interface in `cli/internal/tools/cloud/types.go`:

```go
// VMProvisioner extends CloudProvider with creation capabilities
type VMProvisioner interface {
    CloudProvider

    // Provisioning
    CreateInstance(ctx context.Context, cfg *ProvisionConfig) (*ProvisionResult, error)
    DeleteInstance(ctx context.Context, cfg *CloudConfig, instanceID string) error

    // Templates
    ListTemplates(ctx context.Context, cfg *CloudConfig) ([]VMTemplate, error)
    GetTemplate(ctx context.Context, cfg *CloudConfig, templateID string) (*VMTemplate, error)

    // Snapshots
    CreateSnapshot(ctx context.Context, cfg *CloudConfig, instanceID, name string) (*Snapshot, error)
    RestoreSnapshot(ctx context.Context, cfg *CloudConfig, snapshotID string) (*ProvisionResult, error)
    ListSnapshots(ctx context.Context, cfg *CloudConfig, instanceID string) ([]Snapshot, error)

    // Cost
    EstimateCost(ctx context.Context, cfg *ProvisionConfig) (*CostEstimate, error)
}

type ProvisionConfig struct {
    // Identity
    Name          string            `json:"name"`
    EcosystemID   int               `json:"ecosystem_id"`
    RequestedBy   string            `json:"requested_by"`  // agent slug or user ID

    // Template or custom spec
    TemplateID    string            `json:"template_id,omitempty"`
    CustomSpec    *VMSpec           `json:"custom_spec,omitempty"`

    // Bootstrap
    Bootstrap     *BootstrapConfig  `json:"bootstrap"`

    // Lifecycle
    MaxLifetime   time.Duration     `json:"max_lifetime,omitempty"`   // Auto-destroy after
    IdleTimeout   time.Duration     `json:"idle_timeout,omitempty"`   // Destroy if no activity

    // Budget
    MaxCostUSD    float64           `json:"max_cost_usd,omitempty"`

    // Labels for tracking
    Labels        map[string]string `json:"labels,omitempty"`
}

type VMSpec struct {
    // Compute
    CPUs          int      `json:"cpus"`
    MemoryGB      int      `json:"memory_gb"`
    DiskGB        int      `json:"disk_gb"`
    GPUType       string   `json:"gpu_type,omitempty"`
    GPUCount      int      `json:"gpu_count,omitempty"`

    // Image
    BaseImage     string   `json:"base_image"`      // e.g., "ubuntu-22.04", "windows-11"

    // Network
    PublicIP      bool     `json:"public_ip"`
    AllowedPorts  []int    `json:"allowed_ports,omitempty"`
}

type BootstrapConfig struct {
    // LaborForge connection
    PlatformURL       string            `json:"platform_url"`
    BootstrapToken    string            `json:"bootstrap_token"`    // One-time token
    EcosystemSlug     string            `json:"ecosystem_slug"`

    // Computer control settings
    ControlMode       string            `json:"control_mode"`       // "supervised", "auto_approve", "per_action"
    AllowedAgents     []string          `json:"allowed_agents,omitempty"`
    AllowedActions    []string          `json:"allowed_actions,omitempty"`

    // Additional setup
    InstallPackages   []string          `json:"install_packages,omitempty"`
    RunScripts        []string          `json:"run_scripts,omitempty"`
    InjectSecrets     map[string]string `json:"inject_secrets,omitempty"`  // Secret refs, not values
}

type ProvisionResult struct {
    InstanceID        string            `json:"instance_id"`
    Name              string            `json:"name"`
    Status            string            `json:"status"`
    PublicIP          string            `json:"public_ip,omitempty"`
    PrivateIP         string            `json:"private_ip,omitempty"`

    // Computer control session (once connected)
    ControlSessionID  string            `json:"control_session_id,omitempty"`

    // Cost tracking
    EstimatedHourlyCost float64         `json:"estimated_hourly_cost"`

    // Timing
    CreatedAt         time.Time         `json:"created_at"`
    ReadyAt           time.Time         `json:"ready_at,omitempty"`
    ExpiresAt         time.Time         `json:"expires_at,omitempty"`
}

type VMTemplate struct {
    ID            string            `json:"id"`
    Name          string            `json:"name"`
    Description   string            `json:"description"`
    Category      string            `json:"category"`      // "dev", "browser", "ml", "testing"

    // What's included
    BaseImage     string            `json:"base_image"`
    Spec          VMSpec            `json:"spec"`
    PreInstalled  []string          `json:"pre_installed"` // List of tools/packages

    // Availability
    Providers     []ProviderType    `json:"providers"`     // Which providers support this

    // Cost
    HourlyCostUSD map[ProviderType]float64 `json:"hourly_cost_usd"`
}
```

### 1.2 Bootstrap Token System

New backend service for secure VM bootstrap:

```python
# modules/services/vm_bootstrap_service.py

class VMBootstrapService:
    """
    Generates one-time bootstrap tokens for VM provisioning.
    Tokens encode ecosystem, permissions, and expiry.
    """

    def __init__(self, db: Session, ecosystem_id: int):
        self.db = db
        self.ecosystem_id = ecosystem_id

    def create_bootstrap_token(
        self,
        requested_by: str,  # agent slug or user ID
        control_mode: str = "supervised",
        allowed_agents: List[str] = None,
        allowed_actions: List[str] = None,
        max_lifetime_hours: int = 24,
        metadata: Dict[str, Any] = None,
    ) -> BootstrapToken:
        """
        Create a one-time token for VM bootstrap.

        The token:
        - Is single-use (consumed on first connection)
        - Expires after max_lifetime_hours
        - Contains permission config for computer control session
        - Is cryptographically signed
        """
        token_id = str(uuid.uuid4())

        payload = {
            "token_id": token_id,
            "ecosystem_id": self.ecosystem_id,
            "requested_by": requested_by,
            "control_mode": control_mode,
            "allowed_agents": allowed_agents or [],
            "allowed_actions": allowed_actions or ["screenshot", "click", "type", "scroll"],
            "expires_at": (datetime.utcnow() + timedelta(hours=max_lifetime_hours)).isoformat(),
            "metadata": metadata or {},
        }

        # Sign with ecosystem's signing key
        signed_token = self._sign_payload(payload)

        # Store in DB for single-use verification
        bootstrap_record = VMBootstrapToken(
            token_id=token_id,
            ecosystem_id=self.ecosystem_id,
            token_hash=hashlib.sha256(signed_token.encode()).hexdigest(),
            requested_by=requested_by,
            expires_at=payload["expires_at"],
            consumed=False,
        )
        self.db.add(bootstrap_record)
        self.db.commit()

        return BootstrapToken(
            token=signed_token,
            token_id=token_id,
            expires_at=payload["expires_at"],
        )

    def consume_token(self, token: str) -> Optional[Dict[str, Any]]:
        """
        Validate and consume a bootstrap token.
        Returns the payload if valid, None if invalid/expired/consumed.
        """
        # Verify signature
        payload = self._verify_and_decode(token)
        if not payload:
            return None

        # Check not expired
        if datetime.fromisoformat(payload["expires_at"]) < datetime.utcnow():
            return None

        # Check not already consumed (single-use)
        record = self.db.query(VMBootstrapToken).filter(
            VMBootstrapToken.token_id == payload["token_id"],
            VMBootstrapToken.consumed == False,
        ).first()

        if not record:
            return None

        # Mark as consumed
        record.consumed = True
        record.consumed_at = datetime.utcnow()
        self.db.commit()

        return payload
```

### 1.3 Database Models

```python
# Add to modules/models.py

class VMInstance(Base):
    """Tracks provisioned VM instances."""
    __tablename__ = "vm_instances"

    id = Column(Integer, primary_key=True)
    instance_id = Column(String(128), unique=True, nullable=False, index=True)

    # Identity
    name = Column(String(255), nullable=False)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False)
    requested_by = Column(String(128), nullable=False)  # agent slug or user ID

    # Provider info
    provider = Column(String(50), nullable=False)  # "gcp", "aws", "local", "docker"
    region = Column(String(50), nullable=True)
    zone = Column(String(50), nullable=True)

    # Spec
    template_id = Column(String(128), nullable=True)
    cpus = Column(Integer, nullable=False)
    memory_gb = Column(Integer, nullable=False)
    disk_gb = Column(Integer, nullable=False)
    gpu_type = Column(String(50), nullable=True)

    # Network
    public_ip = Column(String(45), nullable=True)
    private_ip = Column(String(45), nullable=True)

    # Lifecycle
    status = Column(String(50), nullable=False)  # "provisioning", "running", "stopping", "stopped", "terminated", "error"
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now())
    ready_at = Column(TIMESTAMP(timezone=True), nullable=True)
    stopped_at = Column(TIMESTAMP(timezone=True), nullable=True)
    terminated_at = Column(TIMESTAMP(timezone=True), nullable=True)

    # Auto-management
    max_lifetime = Column(Interval, nullable=True)
    idle_timeout = Column(Interval, nullable=True)
    expires_at = Column(TIMESTAMP(timezone=True), nullable=True)
    last_activity_at = Column(TIMESTAMP(timezone=True), nullable=True)

    # Cost tracking
    hourly_cost_usd = Column(Numeric(10, 4), nullable=True)
    total_cost_usd = Column(Numeric(10, 2), default=0)
    max_cost_usd = Column(Numeric(10, 2), nullable=True)

    # Computer control link
    control_session_id = Column(String(64), ForeignKey("computer_control_sessions.session_id"), nullable=True)
    bootstrap_token_id = Column(String(64), nullable=True)

    # Error tracking
    error = Column(Text, nullable=True)

    # Metadata
    labels = Column(JSONB, default={})

    # Relationships
    ecosystem = relationship("Ecosystem", backref="vm_instances")
    control_session = relationship("ComputerControlSession", backref="vm_instance")


class VMBootstrapToken(Base):
    """One-time tokens for VM bootstrap."""
    __tablename__ = "vm_bootstrap_tokens"

    id = Column(Integer, primary_key=True)
    token_id = Column(String(64), unique=True, nullable=False, index=True)
    token_hash = Column(String(128), nullable=False)  # For verification without storing token

    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False)
    requested_by = Column(String(128), nullable=False)

    # Lifecycle
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now())
    expires_at = Column(TIMESTAMP(timezone=True), nullable=False)
    consumed = Column(Boolean, default=False)
    consumed_at = Column(TIMESTAMP(timezone=True), nullable=True)
    consumed_by_instance_id = Column(String(128), nullable=True)


class VMTemplate(Base):
    """VM templates for quick provisioning."""
    __tablename__ = "vm_templates"

    id = Column(Integer, primary_key=True)
    template_id = Column(String(128), unique=True, nullable=False, index=True)

    # Ownership
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=True)  # NULL = system template
    created_by = Column(String(128), nullable=True)

    # Definition
    name = Column(String(255), nullable=False)
    description = Column(Text, nullable=True)
    category = Column(String(50), nullable=False)  # "dev", "browser", "ml", "testing", "custom"

    # Spec
    base_image = Column(String(255), nullable=False)
    cpus = Column(Integer, nullable=False)
    memory_gb = Column(Integer, nullable=False)
    disk_gb = Column(Integer, nullable=False)
    gpu_type = Column(String(50), nullable=True)

    # Bootstrap
    pre_installed = Column(JSONB, default=[])  # List of packages/tools
    setup_scripts = Column(JSONB, default=[])  # Scripts to run on first boot

    # Availability
    providers = Column(JSONB, default=[])  # ["gcp", "aws", "local"]

    # Cost estimates
    hourly_cost_estimates = Column(JSONB, default={})  # {"gcp": 0.05, "aws": 0.04}

    # Status
    is_active = Column(Boolean, default=True)
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now())
    updated_at = Column(TIMESTAMP(timezone=True), onupdate=func.now())
```

---

## Phase 2: Local Provider (QEMU/Docker)

Start with local provisioning for development and testing.

### 2.1 Local VM Provider

```go
// cli/internal/tools/cloud/local.go

type LocalProvider struct {
    qemuPath    string
    imagesPath  string
    socketsPath string
}

func (p *LocalProvider) Name() ProviderType {
    return ProviderLocal
}

func (p *LocalProvider) CreateInstance(ctx context.Context, cfg *ProvisionConfig) (*ProvisionResult, error) {
    // 1. Select or download base image
    imagePath, err := p.ensureImage(cfg.CustomSpec.BaseImage)
    if err != nil {
        return nil, fmt.Errorf("image preparation failed: %w", err)
    }

    // 2. Create VM disk (copy-on-write from base)
    instanceID := fmt.Sprintf("lf-vm-%s", uuid.New().String()[:8])
    diskPath := filepath.Join(p.imagesPath, instanceID, "disk.qcow2")

    if err := p.createDisk(imagePath, diskPath, cfg.CustomSpec.DiskGB); err != nil {
        return nil, fmt.Errorf("disk creation failed: %w", err)
    }

    // 3. Generate cloud-init for bootstrap
    cloudInitISO, err := p.generateCloudInit(instanceID, cfg.Bootstrap)
    if err != nil {
        return nil, fmt.Errorf("cloud-init generation failed: %w", err)
    }

    // 4. Start QEMU process
    qemuArgs := p.buildQEMUArgs(instanceID, diskPath, cloudInitISO, cfg.CustomSpec)
    cmd := exec.CommandContext(ctx, p.qemuPath, qemuArgs...)

    if err := cmd.Start(); err != nil {
        return nil, fmt.Errorf("QEMU start failed: %w", err)
    }

    // 5. Wait for SSH/ready (with timeout)
    readyCtx, cancel := context.WithTimeout(ctx, 5*time.Minute)
    defer cancel()

    ip, err := p.waitForReady(readyCtx, instanceID)
    if err != nil {
        cmd.Process.Kill()
        return nil, fmt.Errorf("VM failed to become ready: %w", err)
    }

    return &ProvisionResult{
        InstanceID:          instanceID,
        Name:                cfg.Name,
        Status:              "running",
        PrivateIP:           ip,
        EstimatedHourlyCost: 0, // Local is free
        CreatedAt:           time.Now(),
        ReadyAt:             time.Now(),
    }, nil
}

func (p *LocalProvider) generateCloudInit(instanceID string, bootstrap *BootstrapConfig) (string, error) {
    // Cloud-init user-data that:
    // 1. Downloads and installs LaborForge CLI
    // 2. Runs `lf connect --bootstrap-token <token>`
    // 3. Installs any additional packages
    // 4. Runs any custom scripts

    userData := fmt.Sprintf(`#cloud-config
package_update: true
packages:
  - curl
  - jq
%s

runcmd:
  # Install LaborForge CLI
  - curl -fsSL %s/install.sh | bash

  # Connect to platform with bootstrap token
  - /usr/local/bin/lf connect \
      --platform-url "%s" \
      --bootstrap-token "%s" \
      --instance-id "%s"

  # Additional setup scripts
%s
`,
        p.formatPackages(bootstrap.InstallPackages),
        bootstrap.PlatformURL,
        bootstrap.PlatformURL,
        bootstrap.BootstrapToken,
        instanceID,
        p.formatScripts(bootstrap.RunScripts),
    )

    // Create ISO with cloud-init
    return p.createCloudInitISO(instanceID, userData)
}
```

### 2.2 Docker Container Provider

For lighter-weight isolation:

```go
// cli/internal/tools/cloud/docker.go

type DockerProvider struct {
    client *docker.Client
}

func (p *DockerProvider) CreateInstance(ctx context.Context, cfg *ProvisionConfig) (*ProvisionResult, error) {
    instanceID := fmt.Sprintf("lf-container-%s", uuid.New().String()[:8])

    // Build container config
    containerConfig := &container.Config{
        Image: p.resolveImage(cfg.CustomSpec.BaseImage),
        Env: []string{
            fmt.Sprintf("LF_PLATFORM_URL=%s", cfg.Bootstrap.PlatformURL),
            fmt.Sprintf("LF_BOOTSTRAP_TOKEN=%s", cfg.Bootstrap.BootstrapToken),
            fmt.Sprintf("LF_INSTANCE_ID=%s", instanceID),
        },
        Labels: map[string]string{
            "laborforge.ecosystem_id": strconv.Itoa(cfg.EcosystemID),
            "laborforge.requested_by": cfg.RequestedBy,
            "laborforge.managed":      "true",
        },
    }

    hostConfig := &container.HostConfig{
        Resources: container.Resources{
            Memory:   int64(cfg.CustomSpec.MemoryGB) * 1024 * 1024 * 1024,
            NanoCPUs: int64(cfg.CustomSpec.CPUs) * 1e9,
        },
        // Security: isolated networking, no privileged
        NetworkMode: "laborforge-vms",
        SecurityOpt: []string{"no-new-privileges"},
    }

    resp, err := p.client.ContainerCreate(ctx, containerConfig, hostConfig, nil, nil, instanceID)
    if err != nil {
        return nil, fmt.Errorf("container creation failed: %w", err)
    }

    if err := p.client.ContainerStart(ctx, resp.ID, container.StartOptions{}); err != nil {
        return nil, fmt.Errorf("container start failed: %w", err)
    }

    // Wait for LF CLI to connect back
    // ...

    return &ProvisionResult{
        InstanceID: instanceID,
        Name:       cfg.Name,
        Status:     "running",
        CreatedAt:  time.Now(),
    }, nil
}
```

---

## Phase 3: Cloud Providers

### 3.1 GCP Implementation

Extend existing GCP provider:

```go
// cli/internal/tools/cloud/gcp_provisioner.go

func (p *GCPProvider) CreateInstance(ctx context.Context, cfg *ProvisionConfig) (*ProvisionResult, error) {
    instanceID := fmt.Sprintf("lf-%s-%s", cfg.Name, uuid.New().String()[:8])

    // Build startup script for bootstrap
    startupScript := p.generateStartupScript(cfg.Bootstrap)

    // Create instance
    instance := &compute.Instance{
        Name:        instanceID,
        MachineType: p.machineType(cfg.CustomSpec.CPUs, cfg.CustomSpec.MemoryGB),
        Zone:        cfg.CloudConfig.Zone,

        Disks: []*compute.AttachedDisk{{
            AutoDelete: true,
            Boot:       true,
            InitializeParams: &compute.AttachedDiskInitializeParams{
                SourceImage: p.resolveImage(cfg.CustomSpec.BaseImage),
                DiskSizeGb:  int64(cfg.CustomSpec.DiskGB),
            },
        }},

        NetworkInterfaces: []*compute.NetworkInterface{{
            Network: "default",
            AccessConfigs: func() []*compute.AccessConfig {
                if cfg.CustomSpec.PublicIP {
                    return []*compute.AccessConfig{{Type: "ONE_TO_ONE_NAT"}}
                }
                return nil
            }(),
        }},

        Metadata: &compute.Metadata{
            Items: []*compute.MetadataItems{
                {Key: "startup-script", Value: &startupScript},
                {Key: "laborforge-ecosystem", Value: strPtr(strconv.Itoa(cfg.EcosystemID))},
                {Key: "laborforge-managed", Value: strPtr("true")},
            },
        },

        Labels: map[string]string{
            "laborforge-ecosystem": strconv.Itoa(cfg.EcosystemID),
            "laborforge-managed":   "true",
        },

        // Service account with minimal permissions
        ServiceAccounts: []*compute.ServiceAccount{{
            Email:  cfg.CloudConfig.ServiceAccount,
            Scopes: []string{"https://www.googleapis.com/auth/cloud-platform"},
        }},
    }

    // GPU if requested
    if cfg.CustomSpec.GPUType != "" {
        instance.GuestAccelerators = []*compute.AcceleratorConfig{{
            AcceleratorType:  p.gpuType(cfg.CustomSpec.GPUType),
            AcceleratorCount: int64(cfg.CustomSpec.GPUCount),
        }}
        instance.Scheduling = &compute.Scheduling{
            OnHostMaintenance: "TERMINATE",
        }
    }

    op, err := p.computeService.Instances.Insert(cfg.CloudConfig.Project, cfg.CloudConfig.Zone, instance).Do()
    if err != nil {
        return nil, fmt.Errorf("GCP instance creation failed: %w", err)
    }

    // Wait for operation
    if err := p.waitForOperation(ctx, op); err != nil {
        return nil, fmt.Errorf("GCP instance creation timeout: %w", err)
    }

    // Get instance details
    created, err := p.computeService.Instances.Get(cfg.CloudConfig.Project, cfg.CloudConfig.Zone, instanceID).Do()
    if err != nil {
        return nil, fmt.Errorf("failed to get created instance: %w", err)
    }

    return &ProvisionResult{
        InstanceID:          instanceID,
        Name:                cfg.Name,
        Status:              "provisioning",
        PublicIP:            p.extractPublicIP(created),
        PrivateIP:           p.extractPrivateIP(created),
        EstimatedHourlyCost: p.estimateHourlyCost(cfg.CustomSpec),
        CreatedAt:           time.Now(),
    }, nil
}
```

---

## Phase 4: CLI Tools

### 4.1 VM Provisioning Tools

```go
// cli/internal/tools/vm/provision.go

type ProvisionVMTool struct{}

func (t *ProvisionVMTool) Name() string { return "provision_vm" }

func (t *ProvisionVMTool) Description() string {
    return "Provision a new VM that connects to LaborForge for computer control"
}

func (t *ProvisionVMTool) Metadata() tools.Metadata {
    return tools.Metadata{
        Category: "vm",
        Parameters: map[string]tools.Parameter{
            "name": {
                Type:        "string",
                Description: "Name for the VM",
                Required:    true,
            },
            "template": {
                Type:        "string",
                Description: "Template ID (e.g., 'browser-ubuntu', 'dev-python', 'ml-pytorch')",
                Required:    false,
            },
            "provider": {
                Type:        "string",
                Description: "Provider: local, docker, gcp, aws",
                Required:    false,
                Default:     "local",
            },
            "cpus": {
                Type:        "integer",
                Description: "Number of CPUs",
                Required:    false,
                Default:     2,
            },
            "memory_gb": {
                Type:        "integer",
                Description: "Memory in GB",
                Required:    false,
                Default:     4,
            },
            "control_mode": {
                Type:        "string",
                Description: "Computer control mode: supervised, auto_approve, per_action",
                Required:    false,
                Default:     "supervised",
            },
            "max_lifetime": {
                Type:        "string",
                Description: "Maximum lifetime (e.g., '4h', '24h', '7d')",
                Required:    false,
                Default:     "24h",
            },
            "allowed_agents": {
                Type:        "array",
                Description: "Agent slugs allowed to control this VM",
                Required:    false,
            },
        },
    }
}

func (t *ProvisionVMTool) Execute(args map[string]any) (*tools.Result, error) {
    // 1. Get bootstrap token from platform
    token, err := t.getBootstrapToken(args)
    if err != nil {
        return nil, fmt.Errorf("failed to get bootstrap token: %w", err)
    }

    // 2. Build provision config
    cfg := t.buildProvisionConfig(args, token)

    // 3. Get provider
    provider, err := cloud.GetProvisioner(cfg.Provider)
    if err != nil {
        return nil, fmt.Errorf("provider not available: %w", err)
    }

    // 4. Provision VM
    result, err := provider.CreateInstance(context.Background(), cfg)
    if err != nil {
        return nil, fmt.Errorf("provisioning failed: %w", err)
    }

    return &tools.Result{
        Success: true,
        Data: map[string]any{
            "instance_id":    result.InstanceID,
            "name":           result.Name,
            "status":         result.Status,
            "public_ip":      result.PublicIP,
            "private_ip":     result.PrivateIP,
            "hourly_cost":    result.EstimatedHourlyCost,
            "expires_at":     result.ExpiresAt,
            "message":        fmt.Sprintf("VM '%s' provisioning started. It will connect to LaborForge automatically.", result.Name),
        },
    }, nil
}
```

### 4.2 Additional VM Tools

```go
// List VMs
type ListVMsTool struct{}
func (t *ListVMsTool) Name() string { return "list_vms" }

// Stop VM
type StopVMTool struct{}
func (t *StopVMTool) Name() string { return "stop_vm" }

// Start VM
type StartVMTool struct{}
func (t *StartVMTool) Name() string { return "start_vm" }

// Destroy VM
type DestroyVMTool struct{}
func (t *DestroyVMTool) Name() string { return "destroy_vm" }

// Snapshot VM
type SnapshotVMTool struct{}
func (t *SnapshotVMTool) Name() string { return "snapshot_vm" }

// Restore from snapshot
type RestoreSnapshotTool struct{}
func (t *RestoreSnapshotTool) Name() string { return "restore_snapshot" }

// Get VM status (including computer control session)
type VMStatusTool struct{}
func (t *VMStatusTool) Name() string { return "vm_status" }
```

---

## Phase 5: Backend Integration

### 5.1 API Endpoints

```python
# modules/api/vm.py

router = APIRouter(prefix="/vm", tags=["vm"])

@router.post("/provision")
async def provision_vm(
    request: ProvisionVMRequest,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ProvisionVMResponse:
    """
    Request VM provisioning.

    Returns immediately with a task ID. VM provisioning happens async.
    """
    service = VMProvisionService(db, ecosystem_id)

    # Create bootstrap token
    bootstrap_service = VMBootstrapService(db, ecosystem_id)
    token = bootstrap_service.create_bootstrap_token(
        requested_by=f"user:{user.id}",
        control_mode=request.control_mode,
        allowed_agents=request.allowed_agents,
        max_lifetime_hours=request.max_lifetime_hours,
    )

    # Queue provisioning task
    task = provision_vm_task.delay(
        ecosystem_id=ecosystem_id,
        provision_config=request.dict(),
        bootstrap_token=token.token,
        requested_by=f"user:{user.id}",
    )

    return ProvisionVMResponse(
        task_id=task.id,
        status="queued",
        message="VM provisioning started",
    )


@router.get("/instances")
async def list_vm_instances(
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    status: Optional[str] = None,
    db: Session = Depends(get_db),
) -> List[VMInstanceResponse]:
    """List VM instances for this ecosystem."""
    query = db.query(VMInstance).filter(VMInstance.ecosystem_id == ecosystem_id)
    if status:
        query = query.filter(VMInstance.status == status)
    return [VMInstanceResponse.from_orm(vm) for vm in query.all()]


@router.get("/instances/{instance_id}")
async def get_vm_instance(
    instance_id: str,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db),
) -> VMInstanceDetailResponse:
    """Get VM instance details including computer control session."""
    vm = db.query(VMInstance).filter(
        VMInstance.instance_id == instance_id,
        VMInstance.ecosystem_id == ecosystem_id,
    ).first()

    if not vm:
        raise HTTPException(404, "VM instance not found")

    return VMInstanceDetailResponse.from_orm(vm)


@router.post("/instances/{instance_id}/stop")
async def stop_vm_instance(...)

@router.post("/instances/{instance_id}/start")
async def start_vm_instance(...)

@router.delete("/instances/{instance_id}")
async def destroy_vm_instance(...)

@router.post("/instances/{instance_id}/snapshot")
async def snapshot_vm_instance(...)
```

### 5.2 Celery Tasks

```python
# modules/tasks/vm_tasks.py

@shared_task(bind=True, max_retries=3)
def provision_vm_task(
    self,
    ecosystem_id: int,
    provision_config: Dict[str, Any],
    bootstrap_token: str,
    requested_by: str,
) -> Dict[str, Any]:
    """
    Provision a VM via the CLI tool.

    This task:
    1. Records the VM instance in the database
    2. Calls the CLI to provision the VM
    3. Waits for the VM to connect back
    4. Updates the database with the connection
    """
    db = SessionLocal()
    try:
        # Create VM instance record
        vm = VMInstance(
            instance_id=f"pending-{uuid.uuid4().hex[:8]}",
            name=provision_config["name"],
            ecosystem_id=ecosystem_id,
            requested_by=requested_by,
            provider=provision_config.get("provider", "local"),
            cpus=provision_config.get("cpus", 2),
            memory_gb=provision_config.get("memory_gb", 4),
            disk_gb=provision_config.get("disk_gb", 20),
            status="provisioning",
        )
        db.add(vm)
        db.commit()

        # Call CLI to provision
        result = subprocess.run(
            ["lf", "vm", "provision", "--json", "--config", json.dumps(provision_config)],
            capture_output=True,
            timeout=600,  # 10 minute timeout
        )

        if result.returncode != 0:
            vm.status = "error"
            vm.error = result.stderr.decode()
            db.commit()
            raise Exception(f"Provisioning failed: {result.stderr.decode()}")

        # Parse result
        provision_result = json.loads(result.stdout)

        # Update VM record
        vm.instance_id = provision_result["instance_id"]
        vm.public_ip = provision_result.get("public_ip")
        vm.private_ip = provision_result.get("private_ip")
        vm.hourly_cost_usd = provision_result.get("hourly_cost", 0)
        vm.status = "running"
        vm.ready_at = datetime.utcnow()

        if provision_config.get("max_lifetime"):
            vm.expires_at = datetime.utcnow() + parse_duration(provision_config["max_lifetime"])

        db.commit()

        return {
            "instance_id": vm.instance_id,
            "status": "running",
            "public_ip": vm.public_ip,
        }

    except Exception as e:
        db.rollback()
        logger.exception(f"VM provisioning failed: {e}")
        raise self.retry(exc=e)
    finally:
        db.close()


@shared_task
def vm_lifecycle_check():
    """
    Periodic task to manage VM lifecycle.

    - Terminate expired VMs
    - Terminate idle VMs (no activity past idle_timeout)
    - Update cost tracking
    - Check budget limits
    """
    db = SessionLocal()
    try:
        now = datetime.utcnow()

        # Find expired VMs
        expired = db.query(VMInstance).filter(
            VMInstance.status == "running",
            VMInstance.expires_at < now,
        ).all()

        for vm in expired:
            logger.info(f"Terminating expired VM: {vm.instance_id}")
            terminate_vm_task.delay(vm.instance_id)

        # Find idle VMs
        idle_vms = db.query(VMInstance).filter(
            VMInstance.status == "running",
            VMInstance.idle_timeout.isnot(None),
            VMInstance.last_activity_at < now - VMInstance.idle_timeout,
        ).all()

        for vm in idle_vms:
            logger.info(f"Terminating idle VM: {vm.instance_id}")
            terminate_vm_task.delay(vm.instance_id)

        # Update cost tracking
        running_vms = db.query(VMInstance).filter(
            VMInstance.status == "running",
        ).all()

        for vm in running_vms:
            if vm.hourly_cost_usd and vm.ready_at:
                hours_running = (now - vm.ready_at).total_seconds() / 3600
                vm.total_cost_usd = vm.hourly_cost_usd * Decimal(str(hours_running))

                # Check budget
                if vm.max_cost_usd and vm.total_cost_usd >= vm.max_cost_usd:
                    logger.warning(f"VM {vm.instance_id} exceeded budget, terminating")
                    terminate_vm_task.delay(vm.instance_id)

        db.commit()

    finally:
        db.close()
```

### 5.3 MCP Server Tools

```python
# modules/mcp_servers/vm/server.py

class VMServer(BaseMCPServer):
    SERVER_NAME = "vm"
    SERVER_VERSION = "1.0.0"

    @mcp_tool(name="provision_vm", description="Provision a new VM for computer control")
    async def provision_vm(
        self,
        name: str,
        template: str = None,
        provider: str = "local",
        cpus: int = 2,
        memory_gb: int = 4,
        control_mode: str = "supervised",
        max_lifetime: str = "24h",
        allowed_agents: List[str] = None,
        ecosystem_id: int = None,
    ) -> Dict[str, Any]:
        """
        Provision a new VM that automatically connects for computer control.

        Templates:
        - browser-ubuntu: Ubuntu with Chrome, Firefox for web research
        - dev-python: Python dev environment with common tools
        - dev-node: Node.js dev environment
        - ml-pytorch: ML environment with PyTorch, CUDA
        - testing-minimal: Minimal Ubuntu for testing

        Providers:
        - local: Local QEMU VM (free, good for dev)
        - docker: Docker container (lightweight, limited)
        - gcp: Google Cloud VM (production, costs money)
        - aws: AWS EC2 (production, costs money)
        """
        # Queue provisioning task
        task = provision_vm_task.delay(
            ecosystem_id=ecosystem_id,
            provision_config={
                "name": name,
                "template": template,
                "provider": provider,
                "cpus": cpus,
                "memory_gb": memory_gb,
                "control_mode": control_mode,
                "max_lifetime": max_lifetime,
                "allowed_agents": allowed_agents or [],
            },
            requested_by=f"agent:{self.agent_slug}",
        )

        return {
            "status": "provisioning",
            "task_id": task.id,
            "message": f"VM '{name}' is being provisioned. Use vm_status to check progress.",
        }

    @mcp_tool(name="list_vms", description="List VMs in this ecosystem")
    async def list_vms(
        self,
        status: str = None,
        ecosystem_id: int = None,
    ) -> Dict[str, Any]:
        """List all VMs, optionally filtered by status."""
        ...

    @mcp_tool(name="vm_status", description="Get detailed VM status")
    async def vm_status(
        self,
        instance_id: str,
        ecosystem_id: int = None,
    ) -> Dict[str, Any]:
        """Get VM status including computer control session info."""
        ...

    @mcp_tool(name="destroy_vm", description="Terminate and destroy a VM")
    async def destroy_vm(
        self,
        instance_id: str,
        ecosystem_id: int = None,
    ) -> Dict[str, Any]:
        """Permanently destroy a VM and all its data."""
        ...
```

---

## Phase 6: Templates

### 6.1 System Templates

```yaml
# imports/packages/platform/system/vm_templates.yaml

templates:
  - id: browser-ubuntu
    name: Browser Research Environment
    description: Ubuntu with Chrome and Firefox for web research
    category: browser
    base_image: ubuntu-22.04
    cpus: 2
    memory_gb: 4
    disk_gb: 30
    providers: [local, docker, gcp, aws]
    pre_installed:
      - google-chrome-stable
      - firefox
      - xvfb
      - x11vnc
      - laborforge-cli
    hourly_cost_estimates:
      gcp: 0.05
      aws: 0.04
      local: 0
      docker: 0

  - id: dev-python
    name: Python Development
    description: Python 3.11 with common data science and web tools
    category: dev
    base_image: ubuntu-22.04
    cpus: 2
    memory_gb: 8
    disk_gb: 50
    providers: [local, docker, gcp, aws]
    pre_installed:
      - python3.11
      - pip
      - virtualenv
      - git
      - docker
      - postgresql-client
      - laborforge-cli
    hourly_cost_estimates:
      gcp: 0.08
      aws: 0.07

  - id: ml-pytorch
    name: ML with PyTorch
    description: PyTorch with CUDA support for ML workloads
    category: ml
    base_image: nvidia-pytorch-23.10
    cpus: 4
    memory_gb: 16
    disk_gb: 100
    gpu_type: nvidia-t4
    providers: [gcp, aws]
    pre_installed:
      - pytorch
      - cuda-toolkit
      - jupyter
      - laborforge-cli
    hourly_cost_estimates:
      gcp: 0.45
      aws: 0.42

  - id: testing-minimal
    name: Minimal Testing
    description: Minimal Ubuntu for quick testing
    category: testing
    base_image: ubuntu-22.04-minimal
    cpus: 1
    memory_gb: 2
    disk_gb: 10
    providers: [local, docker, gcp, aws]
    pre_installed:
      - laborforge-cli
    hourly_cost_estimates:
      gcp: 0.02
      aws: 0.02
      local: 0
      docker: 0
```

---

## Phase 7: Workflow Integration

### 7.1 VM Workflow Nodes

```python
# modules/workflows/nodes/vm.py

class ProvisionVMNode(BaseNode):
    """Workflow node to provision a VM."""

    node_type = "provision_vm"

    async def execute(self, state: WorkflowState, config: Dict) -> WorkflowState:
        # Provision VM and wait for ready
        result = await self.vm_service.provision_and_wait(
            name=config["name"],
            template=config.get("template"),
            control_mode=config.get("control_mode", "supervised"),
            timeout_seconds=config.get("timeout", 600),
        )

        state.variables[config["output_var"]] = {
            "instance_id": result.instance_id,
            "control_session_id": result.control_session_id,
        }

        return state


class VMActionNode(BaseNode):
    """Execute computer control action on a VM."""

    node_type = "vm_action"

    async def execute(self, state: WorkflowState, config: Dict) -> WorkflowState:
        instance_id = state.variables[config["instance_var"]]["instance_id"]

        result = await self.computer_control.execute_action(
            session_id=state.variables[config["instance_var"]]["control_session_id"],
            action_type=config["action_type"],
            params=config.get("params", {}),
        )

        state.variables[config["output_var"]] = result
        return state


class DestroyVMNode(BaseNode):
    """Destroy a VM at end of workflow."""

    node_type = "destroy_vm"

    async def execute(self, state: WorkflowState, config: Dict) -> WorkflowState:
        instance_id = state.variables[config["instance_var"]]["instance_id"]
        await self.vm_service.destroy(instance_id)
        return state
```

---

## Implementation Order

### Phase 1: Foundation (Week 1-2)
1. Database models and migrations
2. Bootstrap token service
3. API endpoints (provision, list, status, destroy)
4. Basic Celery tasks

### Phase 2: Local Provider (Week 2-3)
1. Docker container provider (quickest to implement)
2. CLI tools for VM management
3. Auto-bootstrap with LF CLI
4. Integration with computer control

### Phase 3: Cloud Providers (Week 3-4)
1. GCP provisioner (extend existing)
2. AWS provisioner
3. Cost tracking and budgets

### Phase 4: Templates & Polish (Week 4-5)
1. Template system
2. Snapshot/restore
3. Lifecycle management (auto-shutdown, idle detection)
4. MCP server tools

### Phase 5: Workflow Integration (Week 5-6)
1. Workflow nodes
2. Example workflows
3. Documentation

---

## Security Considerations

1. **Bootstrap tokens** - Single-use, time-limited, cryptographically signed
2. **Network isolation** - VMs in isolated network, only outbound to LaborForge
3. **Credential injection** - Secrets injected at runtime, not baked into images
4. **Cost limits** - Per-VM and per-ecosystem budget caps
5. **Audit logging** - All provisioning/destruction logged
6. **Permission scoping** - VMs inherit ecosystem permissions, can be further restricted

---

## Future Extensions

1. **VM pools** - Pre-warmed VMs for faster startup
2. **Custom images** - Build and save custom VM images
3. **Multi-VM environments** - Spin up clusters of VMs
4. **GPU sharing** - Fractional GPU allocation
5. **Persistent workspaces** - Long-lived dev environments
6. **Federation** - Provision VMs in other LaborForge instances

---
---

# Extension: Governance, Quotas, Jobs & Skills

This extension adds the governance layer, scheduled jobs, and seeded skills for VM provisioning.

---

## Governance Architecture

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                           VM Governance Hierarchy                           │
├─────────────────────────────────────────────────────────────────────────────┤
│                                                                             │
│  ┌─────────────────────────────────────────────────────────────────────┐   │
│  │                     System Defaults (Admin Ecosystem)               │   │
│  │  vm_provisioning:                                                    │   │
│  │    enabled: true                                                     │   │
│  │    default_quotas:                                                   │   │
│  │      max_concurrent_vms: 5                                           │   │
│  │      max_monthly_vm_hours: 100                                       │   │
│  │      max_monthly_cost_usd: 50                                        │   │
│  │    allowed_providers: [local, docker, gcp, aws]                      │   │
│  │    require_approval_for_cloud: true                                  │   │
│  └──────────────────────────────┬──────────────────────────────────────┘   │
│                                 │ inherits                                  │
│  ┌──────────────────────────────▼──────────────────────────────────────┐   │
│  │                     Ecosystem Settings Override                      │   │
│  │  vm_provisioning:                                                    │   │
│  │    enabled: true | false                                             │   │
│  │    quotas:                                                           │   │
│  │      max_concurrent_vms: 10        # override system default         │   │
│  │      max_monthly_vm_hours: 500     # higher for this ecosystem       │   │
│  │    agent_quotas:                                                     │   │
│  │      default: { max_concurrent: 2, max_monthly_hours: 20 }           │   │
│  │      researcher: { max_concurrent: 5, max_monthly_hours: 100 }       │   │
│  │    allowed_providers: [local, docker, gcp]  # no AWS for this eco    │   │
│  │    allowed_templates: [browser-*, dev-*, testing-*]                  │   │
│  │    blocked_templates: [ml-*]               # no GPU VMs              │   │
│  └──────────────────────────────┬──────────────────────────────────────┘   │
│                                 │ inherits                                  │
│  ┌──────────────────────────────▼──────────────────────────────────────┐   │
│  │                     Agent-Level Settings                             │   │
│  │  (in agent.settings or agent.capabilities)                           │   │
│  │  vm_provisioning:                                                    │   │
│  │    enabled: true | false                                             │   │
│  │    max_concurrent_vms: 3                                             │   │
│  │    max_monthly_vm_hours: 50                                          │   │
│  │    allowed_providers: [local, docker]      # agent-specific          │   │
│  │    allowed_templates: [testing-*]          # only testing VMs        │   │
│  │    require_human_approval: true            # all VMs need approval   │   │
│  └─────────────────────────────────────────────────────────────────────┘   │
│                                                                             │
└─────────────────────────────────────────────────────────────────────────────┘
```

---

## Quota System

### Quota Types

| Quota | Scope | Description |
|-------|-------|-------------|
| `max_concurrent_vms` | Ecosystem/Agent | Maximum VMs running at once |
| `max_monthly_vm_hours` | Ecosystem/Agent | Total VM-hours per month |
| `max_monthly_cost_usd` | Ecosystem/Agent | Cost cap per month |
| `max_vm_lifetime_hours` | Ecosystem/Agent | Maximum lifetime per VM |
| `max_daily_provisions` | Ecosystem/Agent | Rate limit on provisioning |
| `max_gpu_vms` | Ecosystem | GPU VM limit (expensive) |

### Quota Mode

```python
class QuotaMode(Enum):
    UNRESTRICTED = "unrestricted"      # No limits (admin ecosystems)
    ENFORCED = "enforced"              # Hard limits, reject over quota
    SOFT_LIMIT = "soft_limit"          # Warn but allow, for monitoring
    APPROVAL_REQUIRED = "approval"     # Require human approval over quota
```

### Database Models

```python
# Add to modules/models.py

class VMQuotaUsage(Base):
    """Tracks VM quota usage per ecosystem and agent."""
    __tablename__ = "vm_quota_usage"
    __table_args__ = (
        Index("ix_vm_quota_usage_ecosystem_period", "ecosystem_id", "period_start"),
        UniqueConstraint("ecosystem_id", "agent_id", "period_start", name="uq_vm_quota_usage"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False)
    agent_id = Column(Integer, ForeignKey("agents.id", ondelete="CASCADE"), nullable=True)  # NULL = ecosystem-level

    # Period tracking (monthly)
    period_start = Column(Date, nullable=False)  # First day of month
    period_end = Column(Date, nullable=False)    # Last day of month

    # Usage counters
    vms_provisioned = Column(Integer, default=0)
    vm_hours_used = Column(Numeric(10, 2), default=0)
    cost_incurred_usd = Column(Numeric(10, 2), default=0)
    gpu_hours_used = Column(Numeric(10, 2), default=0)

    # Peak tracking
    peak_concurrent_vms = Column(Integer, default=0)

    # Timestamps
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now())
    updated_at = Column(TIMESTAMP(timezone=True), onupdate=func.now())


class VMProvisioningApproval(Base):
    """Tracks approval requests for VM provisioning."""
    __tablename__ = "vm_provisioning_approvals"

    id = Column(Integer, primary_key=True)
    approval_id = Column(String(64), unique=True, nullable=False, index=True)

    # Request details
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False)
    requested_by_agent_id = Column(Integer, ForeignKey("agents.id"), nullable=True)
    requested_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)

    # What they want to provision
    provision_config = Column(JSONB, nullable=False)

    # Why approval is needed
    approval_reason = Column(String(255), nullable=False)  # "quota_exceeded", "cloud_provider", "gpu_request"
    quota_details = Column(JSONB, nullable=True)  # Current usage vs limits

    # Status
    status = Column(String(50), default="pending")  # pending, approved, denied, expired
    decided_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    decided_at = Column(TIMESTAMP(timezone=True), nullable=True)
    decision_note = Column(Text, nullable=True)

    # Expiry
    expires_at = Column(TIMESTAMP(timezone=True), nullable=False)

    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now())
```

### Quota Service

```python
# modules/services/vm_quota_service.py

class VMQuotaService:
    """
    Manages VM provisioning quotas and usage tracking.

    Quota resolution follows cascading config pattern:
    Agent settings → Ecosystem settings → Admin ecosystem → System defaults
    """

    def __init__(self, db: Session, ecosystem_id: int):
        self.db = db
        self.ecosystem_id = ecosystem_id
        self.cascading_config = CascadingConfigService(db, ecosystem_id)

    def check_quota(
        self,
        agent_id: Optional[int] = None,
        provision_config: Dict[str, Any] = None,
    ) -> QuotaCheckResult:
        """
        Check if provisioning is allowed under current quotas.

        Returns:
            QuotaCheckResult with allowed status, reasons, and any required approvals
        """
        # Get effective quotas (with cascading)
        quotas = self.get_effective_quotas(agent_id)

        if quotas.mode == QuotaMode.UNRESTRICTED:
            return QuotaCheckResult(allowed=True, mode=QuotaMode.UNRESTRICTED)

        # Get current usage
        usage = self.get_current_usage(agent_id)

        violations = []
        warnings = []

        # Check concurrent VMs
        current_concurrent = self._count_running_vms(agent_id)
        if current_concurrent >= quotas.max_concurrent_vms:
            violations.append(QuotaViolation(
                quota="max_concurrent_vms",
                limit=quotas.max_concurrent_vms,
                current=current_concurrent,
                message=f"Already at maximum concurrent VMs ({quotas.max_concurrent_vms})"
            ))

        # Check monthly VM hours
        if usage.vm_hours_used >= quotas.max_monthly_vm_hours:
            violations.append(QuotaViolation(
                quota="max_monthly_vm_hours",
                limit=quotas.max_monthly_vm_hours,
                current=usage.vm_hours_used,
                message=f"Monthly VM hours exhausted ({usage.vm_hours_used}/{quotas.max_monthly_vm_hours})"
            ))
        elif usage.vm_hours_used >= quotas.max_monthly_vm_hours * 0.8:
            warnings.append(f"80% of monthly VM hours used ({usage.vm_hours_used}/{quotas.max_monthly_vm_hours})")

        # Check monthly cost
        if usage.cost_incurred_usd >= quotas.max_monthly_cost_usd:
            violations.append(QuotaViolation(
                quota="max_monthly_cost_usd",
                limit=quotas.max_monthly_cost_usd,
                current=usage.cost_incurred_usd,
                message=f"Monthly budget exhausted (${usage.cost_incurred_usd}/${quotas.max_monthly_cost_usd})"
            ))

        # Check provider allowlist
        requested_provider = provision_config.get("provider", "local")
        if requested_provider not in quotas.allowed_providers:
            violations.append(QuotaViolation(
                quota="allowed_providers",
                limit=quotas.allowed_providers,
                current=requested_provider,
                message=f"Provider '{requested_provider}' not allowed. Allowed: {quotas.allowed_providers}"
            ))

        # Check template allowlist/blocklist
        requested_template = provision_config.get("template")
        if requested_template:
            if not self._template_allowed(requested_template, quotas):
                violations.append(QuotaViolation(
                    quota="template_restrictions",
                    limit=quotas.allowed_templates,
                    current=requested_template,
                    message=f"Template '{requested_template}' not allowed"
                ))

        # Check if cloud provider requires approval
        if requested_provider in ["gcp", "aws", "azure"] and quotas.require_approval_for_cloud:
            return QuotaCheckResult(
                allowed=False,
                mode=quotas.mode,
                requires_approval=True,
                approval_reason="cloud_provider",
                violations=[],
                warnings=warnings,
            )

        # Check GPU restrictions
        if provision_config.get("gpu_type"):
            gpu_count = self._count_gpu_vms()
            if gpu_count >= quotas.max_gpu_vms:
                violations.append(QuotaViolation(
                    quota="max_gpu_vms",
                    limit=quotas.max_gpu_vms,
                    current=gpu_count,
                    message=f"GPU VM limit reached ({gpu_count}/{quotas.max_gpu_vms})"
                ))

        # Determine result based on mode
        if violations:
            if quotas.mode == QuotaMode.ENFORCED:
                return QuotaCheckResult(
                    allowed=False,
                    mode=quotas.mode,
                    violations=violations,
                    warnings=warnings,
                )
            elif quotas.mode == QuotaMode.APPROVAL_REQUIRED:
                return QuotaCheckResult(
                    allowed=False,
                    mode=quotas.mode,
                    requires_approval=True,
                    approval_reason="quota_exceeded",
                    violations=violations,
                    warnings=warnings,
                )
            elif quotas.mode == QuotaMode.SOFT_LIMIT:
                return QuotaCheckResult(
                    allowed=True,
                    mode=quotas.mode,
                    violations=violations,  # Logged but not blocking
                    warnings=warnings,
                )

        return QuotaCheckResult(
            allowed=True,
            mode=quotas.mode,
            violations=[],
            warnings=warnings,
        )

    def get_effective_quotas(self, agent_id: Optional[int] = None) -> VMQuotas:
        """
        Get effective quotas with cascading resolution.

        Priority: Agent → Ecosystem → Admin Ecosystem → System Defaults
        """
        # Start with system defaults
        quotas = self._get_system_defaults()

        # Overlay admin ecosystem settings
        admin_settings = self.cascading_config.get_admin_setting("vm_provisioning", {})
        quotas = self._merge_quotas(quotas, admin_settings)

        # Overlay ecosystem settings
        eco_settings = self._get_ecosystem_vm_settings()
        quotas = self._merge_quotas(quotas, eco_settings)

        # Overlay agent-specific settings if provided
        if agent_id:
            agent_settings = self._get_agent_vm_settings(agent_id)
            quotas = self._merge_quotas(quotas, agent_settings)

            # Also check ecosystem's agent_quotas for this specific agent
            agent = self.db.query(Agent).filter(Agent.id == agent_id).first()
            if agent and eco_settings.get("agent_quotas", {}).get(agent.slug):
                agent_specific = eco_settings["agent_quotas"][agent.slug]
                quotas = self._merge_quotas(quotas, agent_specific)

        return quotas

    def record_usage(
        self,
        agent_id: Optional[int],
        vm_hours: float = 0,
        cost_usd: float = 0,
        gpu_hours: float = 0,
        vms_provisioned: int = 0,
    ):
        """Record usage against quotas."""
        period_start = date.today().replace(day=1)
        period_end = (period_start + timedelta(days=32)).replace(day=1) - timedelta(days=1)

        # Get or create usage record
        usage = self.db.query(VMQuotaUsage).filter(
            VMQuotaUsage.ecosystem_id == self.ecosystem_id,
            VMQuotaUsage.agent_id == agent_id,
            VMQuotaUsage.period_start == period_start,
        ).first()

        if not usage:
            usage = VMQuotaUsage(
                ecosystem_id=self.ecosystem_id,
                agent_id=agent_id,
                period_start=period_start,
                period_end=period_end,
            )
            self.db.add(usage)

        # Update counters
        usage.vm_hours_used += Decimal(str(vm_hours))
        usage.cost_incurred_usd += Decimal(str(cost_usd))
        usage.gpu_hours_used += Decimal(str(gpu_hours))
        usage.vms_provisioned += vms_provisioned

        # Update peak concurrent
        current_concurrent = self._count_running_vms(agent_id)
        if current_concurrent > usage.peak_concurrent_vms:
            usage.peak_concurrent_vms = current_concurrent

        self.db.commit()

    def _get_system_defaults(self) -> VMQuotas:
        """System-wide defaults."""
        return VMQuotas(
            mode=QuotaMode.ENFORCED,
            max_concurrent_vms=5,
            max_monthly_vm_hours=100,
            max_monthly_cost_usd=50,
            max_vm_lifetime_hours=24,
            max_daily_provisions=10,
            max_gpu_vms=0,  # No GPU by default
            allowed_providers=["local", "docker"],  # Only local by default
            allowed_templates=["*"],
            blocked_templates=[],
            require_approval_for_cloud=True,
        )


@dataclass
class VMQuotas:
    """Effective quotas after cascading resolution."""
    mode: QuotaMode
    max_concurrent_vms: int
    max_monthly_vm_hours: float
    max_monthly_cost_usd: float
    max_vm_lifetime_hours: int
    max_daily_provisions: int
    max_gpu_vms: int
    allowed_providers: List[str]
    allowed_templates: List[str]
    blocked_templates: List[str]
    require_approval_for_cloud: bool


@dataclass
class QuotaCheckResult:
    """Result of quota check."""
    allowed: bool
    mode: QuotaMode
    violations: List[QuotaViolation] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    requires_approval: bool = False
    approval_reason: Optional[str] = None


@dataclass
class QuotaViolation:
    """Details of a quota violation."""
    quota: str
    limit: Any
    current: Any
    message: str
```

### Settings Schema

Add to ecosystem and agent settings:

```yaml
# imports/packages/platform/system/settings_schema.yaml

vm_provisioning:
  type: object
  description: VM provisioning quotas and permissions
  properties:
    enabled:
      type: boolean
      default: true
      description: Whether VM provisioning is enabled

    mode:
      type: string
      enum: [unrestricted, enforced, soft_limit, approval]
      default: enforced
      description: How quotas are enforced

    quotas:
      type: object
      properties:
        max_concurrent_vms:
          type: integer
          default: 5
          description: Maximum VMs running simultaneously
        max_monthly_vm_hours:
          type: number
          default: 100
          description: Total VM-hours allowed per month
        max_monthly_cost_usd:
          type: number
          default: 50
          description: Maximum monthly spend on VMs
        max_vm_lifetime_hours:
          type: integer
          default: 24
          description: Maximum lifetime for a single VM
        max_daily_provisions:
          type: integer
          default: 10
          description: Rate limit on daily provisioning
        max_gpu_vms:
          type: integer
          default: 0
          description: Maximum GPU VMs (expensive)

    allowed_providers:
      type: array
      items:
        type: string
        enum: [local, docker, gcp, aws, azure]
      default: [local, docker]
      description: Which providers agents can use

    allowed_templates:
      type: array
      items:
        type: string
      default: ["*"]
      description: Glob patterns for allowed templates

    blocked_templates:
      type: array
      items:
        type: string
      default: []
      description: Glob patterns for blocked templates

    require_approval_for_cloud:
      type: boolean
      default: true
      description: Require human approval for cloud VMs

    agent_quotas:
      type: object
      additionalProperties:
        $ref: "#/definitions/agent_vm_quota"
      description: Per-agent quota overrides (keyed by agent slug)

definitions:
  agent_vm_quota:
    type: object
    properties:
      max_concurrent_vms:
        type: integer
      max_monthly_vm_hours:
        type: number
      allowed_providers:
        type: array
        items:
          type: string
      allowed_templates:
        type: array
        items:
          type: string
```

---

## Scheduled Jobs

### Job Definitions

```yaml
# imports/packages/platform/system/vm_jobs.yaml

jobs:
  # Lifecycle management
  - slug: vm-lifecycle-check
    name: VM Lifecycle Check
    description: Check for expired, idle, or over-budget VMs and terminate them
    schedule: "*/5 * * * *"  # Every 5 minutes
    function: modules.tasks.vm_tasks.vm_lifecycle_check
    enabled: true
    ecosystem: admin
    priority: high
    tags: [vm, lifecycle, automated]

  - slug: vm-quota-usage-update
    name: VM Quota Usage Update
    description: Update VM-hours and cost tracking for running VMs
    schedule: "*/15 * * * *"  # Every 15 minutes
    function: modules.tasks.vm_tasks.update_quota_usage
    enabled: true
    ecosystem: admin
    priority: normal
    tags: [vm, quotas, automated]

  # Cost management
  - slug: vm-daily-cost-report
    name: VM Daily Cost Report
    description: Generate daily cost summary and check for budget alerts
    schedule: "0 0 * * *"  # Daily at midnight
    function: modules.tasks.vm_tasks.daily_cost_report
    enabled: true
    ecosystem: admin
    priority: normal
    tags: [vm, costs, reporting]

  - slug: vm-monthly-quota-reset
    name: VM Monthly Quota Reset
    description: Create new quota period records at start of month
    schedule: "0 0 1 * *"  # First of each month
    function: modules.tasks.vm_tasks.monthly_quota_reset
    enabled: true
    ecosystem: admin
    priority: high
    tags: [vm, quotas, automated]

  # Cleanup
  - slug: vm-stale-cleanup
    name: VM Stale Resource Cleanup
    description: Clean up orphaned VMs, expired tokens, old records
    schedule: "0 */6 * * *"  # Every 6 hours
    function: modules.tasks.vm_tasks.stale_resource_cleanup
    enabled: true
    ecosystem: admin
    priority: low
    tags: [vm, cleanup, automated]

  # Approval expiry
  - slug: vm-approval-expiry
    name: VM Approval Request Expiry
    description: Expire old pending approval requests
    schedule: "0 * * * *"  # Every hour
    function: modules.tasks.vm_tasks.expire_pending_approvals
    enabled: true
    ecosystem: admin
    priority: low
    tags: [vm, approvals, automated]

  # Analytics
  - slug: vm-usage-analytics
    name: VM Usage Analytics
    description: Compute usage analytics and trends for dashboards
    schedule: "0 */4 * * *"  # Every 4 hours
    function: modules.tasks.vm_tasks.compute_usage_analytics
    enabled: true
    ecosystem: admin
    priority: low
    tags: [vm, analytics, automated]
```

### Celery Tasks

```python
# modules/tasks/vm_tasks.py (additions)

@shared_task(name="modules.tasks.vm_tasks.vm_lifecycle_check")
def vm_lifecycle_check() -> Dict[str, Any]:
    """
    Check for VMs that need lifecycle actions.

    Handles:
    - Expired VMs (past max_lifetime)
    - Idle VMs (no activity past idle_timeout)
    - Over-budget VMs (exceeded max_cost_usd)
    - Disconnected VMs (lost computer control connection)
    """
    db = SessionLocal()
    try:
        now = datetime.now(timezone.utc)
        results = {
            "checked_at": now.isoformat(),
            "expired_terminated": 0,
            "idle_terminated": 0,
            "budget_terminated": 0,
            "disconnected_flagged": 0,
        }

        # Find expired VMs
        expired_vms = db.query(VMInstance).filter(
            VMInstance.status == "running",
            VMInstance.expires_at < now,
        ).all()

        for vm in expired_vms:
            logger.info(f"Terminating expired VM: {vm.instance_id} (expired at {vm.expires_at})")
            terminate_vm_task.delay(vm.instance_id, reason="expired")
            results["expired_terminated"] += 1

        # Find idle VMs (no computer control activity)
        idle_vms = db.query(VMInstance).filter(
            VMInstance.status == "running",
            VMInstance.idle_timeout.isnot(None),
        ).all()

        for vm in idle_vms:
            # Check last activity from computer control session
            if vm.control_session_id:
                session = db.query(ComputerControlSession).filter(
                    ComputerControlSession.session_id == vm.control_session_id
                ).first()

                if session and session.last_heartbeat:
                    idle_since = now - session.last_heartbeat
                    if idle_since > vm.idle_timeout:
                        logger.info(f"Terminating idle VM: {vm.instance_id} (idle for {idle_since})")
                        terminate_vm_task.delay(vm.instance_id, reason="idle")
                        results["idle_terminated"] += 1

        # Check for over-budget VMs
        running_vms = db.query(VMInstance).filter(
            VMInstance.status == "running",
            VMInstance.max_cost_usd.isnot(None),
        ).all()

        for vm in running_vms:
            if vm.total_cost_usd and vm.total_cost_usd >= vm.max_cost_usd:
                logger.warning(f"Terminating over-budget VM: {vm.instance_id} (${vm.total_cost_usd} >= ${vm.max_cost_usd})")
                terminate_vm_task.delay(vm.instance_id, reason="budget_exceeded")
                results["budget_terminated"] += 1

        # Flag disconnected VMs (lost computer control)
        disconnected_threshold = now - timedelta(minutes=15)
        disconnected_vms = db.query(VMInstance).join(
            ComputerControlSession,
            VMInstance.control_session_id == ComputerControlSession.session_id
        ).filter(
            VMInstance.status == "running",
            ComputerControlSession.connected == False,
            ComputerControlSession.last_heartbeat < disconnected_threshold,
        ).all()

        for vm in disconnected_vms:
            if vm.status != "disconnected":
                vm.status = "disconnected"
                results["disconnected_flagged"] += 1

        db.commit()
        logger.info(f"VM lifecycle check completed: {results}")
        return results

    except Exception as e:
        db.rollback()
        logger.exception(f"VM lifecycle check failed: {e}")
        raise
    finally:
        db.close()


@shared_task(name="modules.tasks.vm_tasks.update_quota_usage")
def update_quota_usage() -> Dict[str, Any]:
    """
    Update quota usage counters for running VMs.

    Calculates:
    - VM-hours since last update
    - Cost accumulation
    - GPU-hours if applicable
    """
    db = SessionLocal()
    try:
        now = datetime.now(timezone.utc)
        results = {
            "updated_at": now.isoformat(),
            "vms_updated": 0,
            "total_hours_added": 0,
            "total_cost_added": 0,
        }

        # Get all running VMs
        running_vms = db.query(VMInstance).filter(
            VMInstance.status == "running",
        ).all()

        for vm in running_vms:
            # Calculate time since last update or ready_at
            last_check = vm.updated_at or vm.ready_at
            if not last_check:
                continue

            hours_since_update = (now - last_check).total_seconds() / 3600
            cost_since_update = float(vm.hourly_cost_usd or 0) * hours_since_update

            # Update VM record
            vm.total_cost_usd = (vm.total_cost_usd or 0) + Decimal(str(cost_since_update))
            vm.updated_at = now

            # Update quota usage
            quota_service = VMQuotaService(db, vm.ecosystem_id)
            quota_service.record_usage(
                agent_id=None,  # Could extract from requested_by
                vm_hours=hours_since_update,
                cost_usd=cost_since_update,
                gpu_hours=hours_since_update if vm.gpu_type else 0,
            )

            results["vms_updated"] += 1
            results["total_hours_added"] += hours_since_update
            results["total_cost_added"] += cost_since_update

        db.commit()
        logger.info(f"Quota usage update completed: {results}")
        return results

    except Exception as e:
        db.rollback()
        logger.exception(f"Quota usage update failed: {e}")
        raise
    finally:
        db.close()


@shared_task(name="modules.tasks.vm_tasks.daily_cost_report")
def daily_cost_report() -> Dict[str, Any]:
    """
    Generate daily VM cost report.

    Creates:
    - Per-ecosystem cost summary
    - Budget alerts for ecosystems approaching limits
    - Task for Auditor agent to review high-spend days
    """
    db = SessionLocal()
    try:
        now = datetime.now(timezone.utc)
        yesterday = now - timedelta(days=1)

        # Get costs by ecosystem for yesterday
        costs = db.query(
            VMInstance.ecosystem_id,
            func.sum(VMInstance.total_cost_usd).label("total_cost"),
            func.count(VMInstance.id).label("vm_count"),
        ).filter(
            VMInstance.created_at >= yesterday,
            VMInstance.created_at < now,
        ).group_by(
            VMInstance.ecosystem_id
        ).all()

        report = {
            "report_date": yesterday.date().isoformat(),
            "ecosystems": [],
            "alerts": [],
        }

        for eco_id, total_cost, vm_count in costs:
            # Get ecosystem info
            ecosystem = db.query(Ecosystem).filter(Ecosystem.id == eco_id).first()

            # Check against monthly budget
            quota_service = VMQuotaService(db, eco_id)
            quotas = quota_service.get_effective_quotas()
            usage = quota_service.get_current_usage()

            eco_report = {
                "ecosystem_id": eco_id,
                "ecosystem_name": ecosystem.name if ecosystem else f"Ecosystem {eco_id}",
                "daily_cost": float(total_cost or 0),
                "daily_vms": vm_count,
                "monthly_cost_to_date": float(usage.cost_incurred_usd),
                "monthly_budget": quotas.max_monthly_cost_usd,
                "budget_percent_used": (float(usage.cost_incurred_usd) / quotas.max_monthly_cost_usd * 100) if quotas.max_monthly_cost_usd else 0,
            }
            report["ecosystems"].append(eco_report)

            # Generate alerts
            if eco_report["budget_percent_used"] >= 90:
                report["alerts"].append({
                    "ecosystem_id": eco_id,
                    "type": "budget_critical",
                    "message": f"VM budget at {eco_report['budget_percent_used']:.1f}%",
                })
            elif eco_report["budget_percent_used"] >= 75:
                report["alerts"].append({
                    "ecosystem_id": eco_id,
                    "type": "budget_warning",
                    "message": f"VM budget at {eco_report['budget_percent_used']:.1f}%",
                })

        # If there are alerts, create notification
        if report["alerts"]:
            # Could create a task for Auditor agent or send notifications
            pass

        logger.info(f"Daily cost report generated: {len(report['ecosystems'])} ecosystems, {len(report['alerts'])} alerts")
        return report

    except Exception as e:
        logger.exception(f"Daily cost report failed: {e}")
        raise
    finally:
        db.close()


@shared_task(name="modules.tasks.vm_tasks.monthly_quota_reset")
def monthly_quota_reset() -> Dict[str, Any]:
    """
    Create new quota usage records for the new month.
    Archive previous month's data.
    """
    db = SessionLocal()
    try:
        today = date.today()
        new_period_start = today.replace(day=1)
        new_period_end = (new_period_start + timedelta(days=32)).replace(day=1) - timedelta(days=1)

        # Get all ecosystems
        ecosystems = db.query(Ecosystem).filter(Ecosystem.is_active == True).all()

        results = {
            "period": new_period_start.isoformat(),
            "ecosystems_processed": 0,
        }

        for ecosystem in ecosystems:
            # Create ecosystem-level usage record
            existing = db.query(VMQuotaUsage).filter(
                VMQuotaUsage.ecosystem_id == ecosystem.id,
                VMQuotaUsage.agent_id == None,
                VMQuotaUsage.period_start == new_period_start,
            ).first()

            if not existing:
                usage = VMQuotaUsage(
                    ecosystem_id=ecosystem.id,
                    agent_id=None,
                    period_start=new_period_start,
                    period_end=new_period_end,
                )
                db.add(usage)
                results["ecosystems_processed"] += 1

        db.commit()
        logger.info(f"Monthly quota reset completed: {results}")
        return results

    except Exception as e:
        db.rollback()
        logger.exception(f"Monthly quota reset failed: {e}")
        raise
    finally:
        db.close()


@shared_task(name="modules.tasks.vm_tasks.stale_resource_cleanup")
def stale_resource_cleanup() -> Dict[str, Any]:
    """
    Clean up stale VM-related resources.

    Removes:
    - Orphaned VM records (provider says doesn't exist)
    - Expired bootstrap tokens
    - Old terminated VM records (past retention)
    """
    db = SessionLocal()
    try:
        now = datetime.now(timezone.utc)
        results = {
            "cleaned_at": now.isoformat(),
            "expired_tokens_removed": 0,
            "old_records_archived": 0,
        }

        # Remove expired bootstrap tokens
        expired_tokens = db.query(VMBootstrapToken).filter(
            VMBootstrapToken.expires_at < now,
        ).delete(synchronize_session=False)
        results["expired_tokens_removed"] = expired_tokens

        # Archive old terminated VMs (older than 90 days)
        archive_threshold = now - timedelta(days=90)
        old_vms = db.query(VMInstance).filter(
            VMInstance.status == "terminated",
            VMInstance.terminated_at < archive_threshold,
        ).all()

        for vm in old_vms:
            # Could move to archive table or just delete
            # For now, just count
            results["old_records_archived"] += 1

        db.commit()
        logger.info(f"Stale resource cleanup completed: {results}")
        return results

    except Exception as e:
        db.rollback()
        logger.exception(f"Stale resource cleanup failed: {e}")
        raise
    finally:
        db.close()


@shared_task(name="modules.tasks.vm_tasks.expire_pending_approvals")
def expire_pending_approvals() -> Dict[str, Any]:
    """Expire old pending approval requests."""
    db = SessionLocal()
    try:
        now = datetime.now(timezone.utc)

        expired = db.query(VMProvisioningApproval).filter(
            VMProvisioningApproval.status == "pending",
            VMProvisioningApproval.expires_at < now,
        ).update(
            {"status": "expired"},
            synchronize_session=False
        )

        db.commit()
        logger.info(f"Expired {expired} pending VM approval requests")
        return {"expired_count": expired}

    except Exception as e:
        db.rollback()
        logger.exception(f"Approval expiry failed: {e}")
        raise
    finally:
        db.close()
```

---

## Skills

### Skill Definitions

```yaml
# imports/packages/platform/skills/vm_provisioning.yaml

skill:
  slug: vm-provision
  name: Provision VM
  description: |
    Provision a new virtual machine that automatically connects to LaborForge
    for computer control. The VM will be ready for remote operations within minutes.

    Use this when you need:
    - An isolated environment to run untrusted code
    - A browser environment for web research
    - A clean testing environment
    - A development workspace

  category: infrastructure
  tags: [vm, provisioning, computer-control, sandbox]

  # Capability requirement - agents need this capability to use
  required_capabilities: [vm_provisioning]

  # Input schema
  input_schema:
    type: object
    required: [name]
    properties:
      name:
        type: string
        description: Name for the VM (lowercase, alphanumeric, hyphens)
        pattern: "^[a-z0-9][a-z0-9-]{0,62}[a-z0-9]$"

      template:
        type: string
        description: |
          Template to use. Options:
          - browser-ubuntu: Chrome/Firefox for web research
          - dev-python: Python development environment
          - dev-node: Node.js development environment
          - ml-pytorch: PyTorch with GPU support
          - testing-minimal: Minimal environment for quick tests
        enum: [browser-ubuntu, dev-python, dev-node, ml-pytorch, testing-minimal]
        default: testing-minimal

      provider:
        type: string
        description: Where to run the VM (local is free, cloud costs money)
        enum: [local, docker, gcp, aws]
        default: local

      cpus:
        type: integer
        description: Number of CPU cores
        minimum: 1
        maximum: 16
        default: 2

      memory_gb:
        type: integer
        description: Memory in GB
        minimum: 1
        maximum: 64
        default: 4

      max_lifetime:
        type: string
        description: Maximum VM lifetime (e.g., "4h", "24h", "7d")
        default: "24h"

      control_mode:
        type: string
        description: How computer control actions are approved
        enum: [supervised, auto_approve, per_action]
        default: supervised

  # Output schema
  output_schema:
    type: object
    properties:
      instance_id:
        type: string
        description: Unique VM instance ID
      status:
        type: string
        description: Current status (provisioning, running, error)
      message:
        type: string
        description: Human-readable status message
      estimated_ready_time:
        type: string
        description: Estimated time until VM is ready

  # MCP tool mapping
  mcp_tool:
    server: vm
    tool: provision_vm

  # Example usage
  examples:
    - input:
        name: research-browser
        template: browser-ubuntu
        max_lifetime: "4h"
      description: Provision a browser VM for 4 hours of web research

    - input:
        name: test-runner
        template: testing-minimal
        provider: docker
        max_lifetime: "1h"
      description: Quick throwaway container for running tests

---

# imports/packages/platform/skills/vm_manage.yaml

skill:
  slug: vm-manage
  name: Manage VMs
  description: |
    List, stop, start, or destroy virtual machines. Use this to check on
    your VMs, clean up when done, or pause VMs to save costs.

  category: infrastructure
  tags: [vm, management, lifecycle]
  required_capabilities: [vm_provisioning]

  input_schema:
    type: object
    required: [action]
    properties:
      action:
        type: string
        enum: [list, status, stop, start, destroy]
        description: Action to perform

      instance_id:
        type: string
        description: VM instance ID (required for status/stop/start/destroy)

      status_filter:
        type: string
        enum: [running, stopped, all]
        description: Filter for list action
        default: all

  mcp_tool:
    server: vm
    tool: manage_vm

---

# imports/packages/platform/skills/vm_snapshot.yaml

skill:
  slug: vm-snapshot
  name: VM Snapshots
  description: |
    Create and restore VM snapshots. Useful for saving state before
    risky operations, or for creating checkpoints you can return to.

  category: infrastructure
  tags: [vm, snapshots, backup]
  required_capabilities: [vm_provisioning, vm_snapshots]

  input_schema:
    type: object
    required: [action, instance_id]
    properties:
      action:
        type: string
        enum: [create, restore, list, delete]
        description: Snapshot action

      instance_id:
        type: string
        description: VM instance ID

      snapshot_name:
        type: string
        description: Name for new snapshot (create) or snapshot to restore/delete

      description:
        type: string
        description: Description for the snapshot

  mcp_tool:
    server: vm
    tool: vm_snapshot

---

# imports/packages/platform/skills/sandbox_execute.yaml

skill:
  slug: sandbox-execute
  name: Sandbox Execute
  description: |
    Execute code or commands in an isolated sandbox VM. Automatically
    provisions a VM, runs your code, captures output, and destroys the VM.

    Perfect for:
    - Running untrusted code safely
    - Testing in a clean environment
    - Executing potentially dangerous operations

  category: execution
  tags: [sandbox, execution, isolation, security]
  required_capabilities: [vm_provisioning, code_execution]

  input_schema:
    type: object
    required: [code]
    properties:
      code:
        type: string
        description: Code or commands to execute

      language:
        type: string
        enum: [python, bash, node, ruby]
        description: Language/interpreter to use
        default: bash

      timeout_seconds:
        type: integer
        description: Maximum execution time
        minimum: 10
        maximum: 3600
        default: 300

      template:
        type: string
        description: VM template to use
        default: testing-minimal

      capture_artifacts:
        type: boolean
        description: Whether to capture output files
        default: false

      artifacts_pattern:
        type: string
        description: Glob pattern for files to capture
        default: "**/*.{txt,json,csv,log}"

  output_schema:
    type: object
    properties:
      exit_code:
        type: integer
      stdout:
        type: string
      stderr:
        type: string
      artifacts:
        type: array
        items:
          type: object
          properties:
            path:
              type: string
            content:
              type: string
      execution_time_seconds:
        type: number

  # This is a composite skill - needs custom implementation
  implementation:
    type: workflow
    steps:
      - provision_vm:
          template: "{{ template }}"
          max_lifetime: "{{ timeout_seconds + 300 }}s"
          control_mode: auto_approve
      - wait_for_ready:
          timeout: 300
      - execute_code:
          code: "{{ code }}"
          language: "{{ language }}"
          timeout: "{{ timeout_seconds }}"
      - capture_artifacts:
          if: "{{ capture_artifacts }}"
          pattern: "{{ artifacts_pattern }}"
      - destroy_vm:
          always: true

---

# imports/packages/platform/skills/vm_quota_check.yaml

skill:
  slug: vm-quota-check
  name: Check VM Quota
  description: |
    Check your current VM quota usage and limits. Useful before provisioning
    to see if you have capacity available.

  category: infrastructure
  tags: [vm, quotas, limits]
  required_capabilities: []  # Anyone can check their quota

  input_schema:
    type: object
    properties:
      include_breakdown:
        type: boolean
        description: Include per-VM breakdown of current usage
        default: false

  output_schema:
    type: object
    properties:
      quotas:
        type: object
        description: Current quota limits
      usage:
        type: object
        description: Current usage against quotas
      available:
        type: object
        description: Remaining capacity
      running_vms:
        type: array
        description: List of currently running VMs (if breakdown requested)

  mcp_tool:
    server: vm
    tool: quota_check
```

### Capability Definitions

```yaml
# imports/packages/platform/system/capability_taxonomy.yaml (additions)

capabilities:
  # VM Provisioning capabilities
  - slug: vm_provisioning
    name: VM Provisioning
    description: Ability to provision and manage virtual machines
    category: infrastructure
    risk_level: high
    requires_approval: true
    implies: []

  - slug: vm_provisioning_cloud
    name: Cloud VM Provisioning
    description: Ability to provision VMs on cloud providers (GCP, AWS)
    category: infrastructure
    risk_level: critical
    requires_approval: true
    implies: [vm_provisioning]
    cost_implications: true

  - slug: vm_snapshots
    name: VM Snapshots
    description: Ability to create and restore VM snapshots
    category: infrastructure
    risk_level: medium
    implies: [vm_provisioning]

  - slug: vm_gpu
    name: GPU VM Provisioning
    description: Ability to provision GPU-enabled VMs
    category: infrastructure
    risk_level: critical
    requires_approval: true
    implies: [vm_provisioning]
    cost_implications: true

  - slug: sandbox_execution
    name: Sandbox Code Execution
    description: Ability to execute code in isolated VM sandboxes
    category: execution
    risk_level: high
    implies: [vm_provisioning, code_execution]
```

### Agent Configuration Examples

```yaml
# Example: Researcher agent with limited VM access
# imports/packages/agents/researcher/agent.yaml

agent:
  slug: researcher
  name: Researcher

  capabilities:
    - vm_provisioning  # Can provision VMs
    # Note: does NOT have vm_provisioning_cloud or vm_gpu

  settings:
    vm_provisioning:
      enabled: true
      max_concurrent_vms: 2
      max_monthly_vm_hours: 20
      allowed_providers: [local, docker]  # No cloud
      allowed_templates: [browser-*, testing-*]  # Only browser and testing
      require_human_approval: false  # Auto-approve within quota

---

# Example: ML Engineer agent with GPU access
# imports/packages/agents/ml-engineer/agent.yaml

agent:
  slug: ml-engineer
  name: ML Engineer

  capabilities:
    - vm_provisioning
    - vm_provisioning_cloud
    - vm_gpu

  settings:
    vm_provisioning:
      enabled: true
      max_concurrent_vms: 3
      max_monthly_vm_hours: 100
      allowed_providers: [local, docker, gcp]
      allowed_templates: ["*"]  # All templates
      require_human_approval: false

---

# Example: Intern agent with no VM access
# imports/packages/agents/intern/agent.yaml

agent:
  slug: intern
  name: Intern

  capabilities: []  # No vm_provisioning capability

  settings:
    vm_provisioning:
      enabled: false  # Explicitly disabled
```

---

## API Endpoints for Governance

```python
# modules/api/vm.py (additions)

@router.get("/quotas")
async def get_vm_quotas(
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db),
) -> VMQuotasResponse:
    """Get current VM quotas for this ecosystem."""
    service = VMQuotaService(db, ecosystem_id)
    quotas = service.get_effective_quotas()
    usage = service.get_current_usage()

    return VMQuotasResponse(
        quotas=quotas,
        usage=usage,
        available={
            "concurrent_vms": quotas.max_concurrent_vms - service._count_running_vms(),
            "monthly_vm_hours": quotas.max_monthly_vm_hours - float(usage.vm_hours_used),
            "monthly_cost_usd": quotas.max_monthly_cost_usd - float(usage.cost_incurred_usd),
        }
    )


@router.get("/quotas/agent/{agent_id}")
async def get_agent_vm_quotas(
    agent_id: int,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db),
) -> VMQuotasResponse:
    """Get VM quotas for a specific agent."""
    service = VMQuotaService(db, ecosystem_id)
    quotas = service.get_effective_quotas(agent_id)
    usage = service.get_current_usage(agent_id)

    return VMQuotasResponse(quotas=quotas, usage=usage)


@router.get("/approvals")
async def list_approval_requests(
    status: Optional[str] = "pending",
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> List[VMApprovalResponse]:
    """List VM provisioning approval requests."""
    query = db.query(VMProvisioningApproval).filter(
        VMProvisioningApproval.ecosystem_id == ecosystem_id,
    )
    if status:
        query = query.filter(VMProvisioningApproval.status == status)

    return [VMApprovalResponse.from_orm(a) for a in query.all()]


@router.post("/approvals/{approval_id}/decide")
async def decide_approval(
    approval_id: str,
    decision: ApprovalDecision,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> VMApprovalResponse:
    """Approve or deny a VM provisioning request."""
    approval = db.query(VMProvisioningApproval).filter(
        VMProvisioningApproval.approval_id == approval_id,
        VMProvisioningApproval.ecosystem_id == ecosystem_id,
        VMProvisioningApproval.status == "pending",
    ).first()

    if not approval:
        raise HTTPException(404, "Approval request not found")

    approval.status = decision.decision  # "approved" or "denied"
    approval.decided_by_user_id = user.id
    approval.decided_at = datetime.utcnow()
    approval.decision_note = decision.note

    db.commit()

    # If approved, trigger provisioning
    if decision.decision == "approved":
        provision_vm_task.delay(
            ecosystem_id=ecosystem_id,
            provision_config=approval.provision_config,
            requested_by=approval.requested_by_agent_id or f"user:{approval.requested_by_user_id}",
            approval_id=approval_id,
        )

    return VMApprovalResponse.from_orm(approval)
```

---

## Updated Implementation Order

| Phase | Focus | Deliverables |
|-------|-------|--------------|
| 1a | Foundation | DB models, migrations, basic API |
| 1b | **Quota System** | Quota service, settings schema, cascading config |
| 2a | Local Provider | Docker provider, CLI tools |
| 2b | **Skills & Capabilities** | Seed skills, capability taxonomy |
| 3a | Cloud Providers | GCP/AWS provisioners |
| 3b | **Approval Workflow** | Approval API, notification to users |
| 4a | Templates | Template system, presets |
| 4b | **Jobs** | Lifecycle, cost tracking, cleanup jobs |
| 5 | Workflows | VM workflow nodes, sandbox-execute skill |

---

## Summary

This extension adds:

1. **Quota System** - Hierarchical limits (System → Ecosystem → Agent) with enforced/soft/approval modes
2. **6 Scheduled Jobs** - Lifecycle, cost tracking, quota reset, cleanup, analytics
3. **5 Skills** - vm-provision, vm-manage, vm-snapshot, sandbox-execute, vm-quota-check
4. **4 Capabilities** - vm_provisioning, vm_provisioning_cloud, vm_snapshots, vm_gpu
5. **Approval Workflow** - For over-quota or cloud VM requests
6. **Usage Tracking** - Per-ecosystem and per-agent VM-hours, costs, concurrent counts

Agents get VM access based on:
1. Having the `vm_provisioning` capability
2. Ecosystem-level quotas
3. Agent-specific quota overrides
4. Template/provider allowlists

---

## Seeding Integration (Platform Ecosystems Only)

VM provisioning is restricted to **platform ecosystems only** (admin, brand/laborforge, social/the-lofts). This is enforced through the cascading config and seeding systems.

### Integration Points

#### 1. SETTINGS_TO_SYNC (settings_merge.py)

The `vm_provisioning` setting is added to the whitelist of settings that sync from YAML:

```python
# modules/services/entity_management/settings_merge.py

SETTINGS_TO_SYNC: List[str] = [
    # ... existing settings ...

    # VM provisioning (platform ecosystems only)
    "vm_provisioning",              # VM provisioning quotas and permissions
]
```

This ensures that `vm_provisioning` settings defined in ecosystem YAML files are persisted to the database during seeding.

#### 2. Access Control Sets (constants.py)

VM provisioning settings are protected as admin/superuser-only:

```python
# modules/constants.py

# Settings only admins/superusers can READ (security-sensitive)
ADMIN_ONLY_SETTINGS = {
    "platform_ecosystems",
    "activity_control",
    "session_config",
    "circuit_breaker_exempt",
    "vm_provisioning",  # Added
}

# Settings only superusers can WRITE (platform-level)
SUPERUSER_ONLY_SETTINGS = {
    "platform_ecosystems",
    "circuit_breaker_exempt",
    "vm_provisioning",  # Added
}
```

This prevents non-admin users from viewing or modifying VM provisioning settings via the Settings API.

#### 3. Admin Ecosystem YAML (Source of Truth)

The admin ecosystem defines platform-wide defaults:

```yaml
# imports/packages/platform/ecosystems/admin/ecosystem.yaml

settings:
  vm_provisioning:
    enabled: true
    mode: unrestricted  # Admin has no limits

    default_quotas:
      max_concurrent_vms: 10
      max_monthly_vm_hours: 500
      max_monthly_cost_usd: 200
      max_vm_lifetime_hours: 72
      max_daily_provisions: 20
      max_gpu_vms: 2

    allowed_providers:
      - local
      - docker
      - gcp
      - aws

    require_approval_for_cloud: false

    # Platform ecosystem quota caps
    ecosystem_quota_caps:
      laborforge:
        max_concurrent_vms: 5
        max_monthly_vm_hours: 100
        # ...
      the-lofts:
        max_concurrent_vms: 3
        max_monthly_vm_hours: 50
        # ...
```

#### 4. Platform Ecosystem Restriction

Non-platform ecosystems are **blocked from enabling VM provisioning**. The enforcement happens in `VMQuotaService`:

```python
# modules/services/vm_quota_service.py

class VMQuotaService:
    def __init__(self, db: Session, ecosystem_id: int):
        self.db = db
        self.ecosystem_id = ecosystem_id
        self.cascading_config = CascadingConfigService(db, ecosystem_id)

    def is_platform_ecosystem(self) -> bool:
        """Check if current ecosystem is a platform ecosystem."""
        # Get platform_ecosystems from admin ecosystem settings
        admin_settings = self.cascading_config.get_admin_setting("platform_ecosystems", {})

        # Get current ecosystem slug
        ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == self.ecosystem_id).first()
        if not ecosystem:
            return False

        # Check if slug matches any platform ecosystem role
        platform_slugs = set(admin_settings.values())
        return ecosystem.slug in platform_slugs

    def check_quota(self, agent_id: Optional[int] = None, ...) -> QuotaCheckResult:
        # Block non-platform ecosystems immediately
        if not self.is_platform_ecosystem():
            return QuotaCheckResult(
                allowed=False,
                mode=QuotaMode.ENFORCED,
                violations=[QuotaViolation(
                    quota="platform_restriction",
                    limit="platform ecosystems only",
                    current=self.ecosystem_id,
                    message="VM provisioning is only available to platform ecosystems"
                )],
            )

        # ... rest of quota checking
```

### Cascading Config Resolution

Quota resolution follows the standard cascading pattern:

```
Agent settings → Ecosystem settings → Admin ecosystem → System defaults
```

With the additional constraint that **only platform ecosystems can enable VM provisioning**.

For non-platform ecosystems:
- `vm_provisioning.enabled` is always `false`
- Attempting to override via YAML or API is silently ignored
- The service layer rejects all provisioning requests

For platform ecosystems:
- Inherits defaults from admin ecosystem
- Can lower quotas but not exceed admin-defined caps
- Can restrict providers/templates further

### Seeding Flow

When `python -m modules.seed_complete_database` runs:

1. **Admin ecosystem** seeds first with `vm_provisioning` defaults
2. **Platform ecosystems** (laborforge, the-lofts) inherit and can override within caps
3. **Tenant ecosystems** do NOT receive `vm_provisioning` settings (blocked)

### Verification

After seeding, verify platform restriction:

```bash
# Check admin ecosystem has vm_provisioning
docker exec laborforge-dev-api-1 python -c "
from modules.database import get_db_session
from modules.models import Ecosystem
db = next(get_db_session())
admin = db.query(Ecosystem).filter(Ecosystem.slug == 'admin').first()
print(admin.settings.get('vm_provisioning', {}).get('enabled'))
"
# Expected: True

# Check non-platform ecosystem does NOT have vm_provisioning enabled
docker exec laborforge-dev-api-1 python -c "
from modules.database import get_db_session
from modules.models import Ecosystem
db = next(get_db_session())
# Replace with a tenant ecosystem slug if one exists
tenant = db.query(Ecosystem).filter(Ecosystem.slug == 'some-tenant').first()
if tenant:
    print(tenant.settings.get('vm_provisioning', {}).get('enabled', False))
else:
    print('No tenant ecosystem found')
"
# Expected: False
```
