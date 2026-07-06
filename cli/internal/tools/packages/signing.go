// Package packages provides tools for managing LaborForge package signing and security.
//
// Package Signing Architecture:
//   - All packages must have valid Ed25519 signatures
//   - Unsigned packages are automatically rejected during import
//   - Signing is integrated into the build/deploy pipeline
//   - Federation-aware: each instance can have its own signing keypair
//
// Security Model:
//   - Private keys MUST be kept secure and never committed
//   - Public keys can be distributed for verification
//   - Signing happens at build time, not runtime
//   - Guard agent validates signatures on import
package packages

import (
	"encoding/json"
	"fmt"
	"strconv"
	"strings"

	"github.com/laborforge/cli/internal/executil"

	"github.com/laborforge/cli/internal/tools"
)

// SigningStatusTool shows the current package signing status
type SigningStatusTool struct{}

func (t *SigningStatusTool) Name() string { return "package_signing_status" }

func (t *SigningStatusTool) Description() string {
	return "Show the current package signing status. Returns whether signing keys exist, their fingerprint, and how many packages are signed vs unsigned."
}

func (t *SigningStatusTool) Parameters() map[string]any {
	return map[string]any{
		"type":       "object",
		"properties": map[string]any{},
	}
}

func (t *SigningStatusTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category:       tools.CategoryPackages,
		RequiresDocker: true,
		RequiresAPI:    false,
	}
}

func (t *SigningStatusTool) Execute(args map[string]any) (*tools.Result, error) {
	script := `
import json
import sys
from pathlib import Path

project_root = Path(__file__).parent if '__file__' in dir() else Path('/app')

# Check for keys
keys_dir = project_root / 'keys'
private_key_path = keys_dir / 'manifest_private.pem'
public_key_path = keys_dir / 'manifest_public.pem'

result = {
    'keys_exist': False,
    'private_key_exists': private_key_path.exists(),
    'public_key_exists': public_key_path.exists(),
    'fingerprint': None,
    'packages_total': 0,
    'packages_signed': 0,
    'packages_unsigned': 0,
    'packages_invalid': 0,
}

if private_key_path.exists() and public_key_path.exists():
    result['keys_exist'] = True
    try:
        from modules.import_package.signature_verifier import ManifestSignatureVerifier
        verifier = ManifestSignatureVerifier(public_key_path=public_key_path)
        result['fingerprint'] = verifier.get_key_fingerprint()
    except Exception as e:
        result['key_error'] = str(e)

# Count packages
packages_dir = project_root / 'imports' / 'packages'
if packages_dir.exists():
    for manifest_path in packages_dir.rglob('manifest.json'):
        if any(part.startswith('_') or part.startswith('.') for part in manifest_path.parts):
            continue
        result['packages_total'] += 1
        try:
            import json as json_lib
            with open(manifest_path, 'r') as f:
                manifest = json_lib.load(f)
            if 'signature' in manifest:
                if result['keys_exist']:
                    is_valid, _ = verifier.verify_manifest_dict(manifest)
                    if is_valid:
                        result['packages_signed'] += 1
                    else:
                        result['packages_invalid'] += 1
                else:
                    result['packages_signed'] += 1  # Can't verify without keys
            else:
                result['packages_unsigned'] += 1
        except Exception:
            result['packages_invalid'] += 1

print(json.dumps(result))
`
	cmd := executil.Command("docker", "exec", "laborforge-dev-api-1", "python", "-c", script)
	output, err := cmd.Output()
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   fmt.Sprintf("Failed to get signing status: %v", err),
		}, nil
	}

	var result map[string]any
	if err := json.Unmarshal(output, &result); err != nil {
		return &tools.Result{
			Success: false,
			Error:   fmt.Sprintf("Failed to parse response: %v", err),
		}, nil
	}

	keysExist, _ := result["keys_exist"].(bool)
	var sb strings.Builder
	sb.WriteString("Package Signing Status\n")
	sb.WriteString("======================\n\n")

	if keysExist {
		sb.WriteString("Signing Keys: CONFIGURED\n")
		if fp, ok := result["fingerprint"].(string); ok {
			sb.WriteString(fmt.Sprintf("  Fingerprint: %s\n", fp))
		}
	} else {
		sb.WriteString("Signing Keys: NOT CONFIGURED\n")
		sb.WriteString("  Run 'package_generate_keys' to create signing keypair\n")
	}

	total, _ := result["packages_total"].(float64)
	signed, _ := result["packages_signed"].(float64)
	unsigned, _ := result["packages_unsigned"].(float64)
	invalid, _ := result["packages_invalid"].(float64)

	sb.WriteString(fmt.Sprintf("\nPackages:\n"))
	sb.WriteString(fmt.Sprintf("  Total:    %d\n", int(total)))
	sb.WriteString(fmt.Sprintf("  Signed:   %d\n", int(signed)))
	sb.WriteString(fmt.Sprintf("  Unsigned: %d\n", int(unsigned)))
	if invalid > 0 {
		sb.WriteString(fmt.Sprintf("  Invalid:  %d\n", int(invalid)))
	}

	if unsigned > 0 {
		sb.WriteString(fmt.Sprintf("\nAction Required: %d packages need signing\n", int(unsigned)))
		sb.WriteString("  Run 'package_sign_all' to sign all unsigned packages\n")
	} else if total > 0 {
		sb.WriteString("\nAll packages are signed and valid.\n")
	}

	return &tools.Result{
		Success: true,
		Message: sb.String(),
		Data:    result,
	}, nil
}

// GenerateKeysTool generates new Ed25519 signing keypair
type GenerateKeysTool struct{}

func (t *GenerateKeysTool) Name() string { return "package_generate_keys" }

func (t *GenerateKeysTool) Description() string {
	return "Generate a new Ed25519 keypair for package manifest signing. The private key is stored securely and must never be committed to git. The public key can be distributed."
}

func (t *GenerateKeysTool) Parameters() map[string]any {
	return map[string]any{
		"type": "object",
		"properties": map[string]any{
			"force": map[string]any{
				"type":        "boolean",
				"description": "Overwrite existing keys if they exist",
				"default":     false,
			},
		},
	}
}

func (t *GenerateKeysTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category:       tools.CategoryPackages,
		RequiresDocker: true,
		RequiresAPI:    false,
		Dangerous:      true, // Can overwrite existing keys
	}
}

func (t *GenerateKeysTool) Execute(args map[string]any) (*tools.Result, error) {
	force, _ := args["force"].(bool)

	forceFlag := "False"
	if force {
		forceFlag = "True"
	}

	script := fmt.Sprintf(`
import json
import sys
from pathlib import Path

project_root = Path('/app')
keys_dir = project_root / 'keys'
private_key_path = keys_dir / 'manifest_private.pem'
public_key_path = keys_dir / 'manifest_public.pem'

force = %s

# Check if keys already exist
if private_key_path.exists() and not force:
    print(json.dumps({
        'success': False,
        'error': 'Signing keys already exist. Use force=true to overwrite.',
        'private_key_path': str(private_key_path),
    }))
    sys.exit(0)

try:
    from modules.import_package.signature_verifier import generate_signing_keypair
    fingerprint, _ = generate_signing_keypair(private_key_path, public_key_path)
    print(json.dumps({
        'success': True,
        'fingerprint': fingerprint,
        'private_key_path': str(private_key_path),
        'public_key_path': str(public_key_path),
    }))
except Exception as e:
    print(json.dumps({
        'success': False,
        'error': str(e),
    }))
`, forceFlag)

	cmd := executil.Command("docker", "exec", "laborforge-dev-api-1", "python", "-c", script)
	output, err := cmd.Output()
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   fmt.Sprintf("Failed to generate keys: %v", err),
		}, nil
	}

	var result map[string]any
	if err := json.Unmarshal(output, &result); err != nil {
		return &tools.Result{
			Success: false,
			Error:   fmt.Sprintf("Failed to parse response: %v", err),
		}, nil
	}

	success, _ := result["success"].(bool)
	if !success {
		errMsg, _ := result["error"].(string)
		return &tools.Result{
			Success: false,
			Error:   errMsg,
			Data:    result,
		}, nil
	}

	var sb strings.Builder
	sb.WriteString("Signing Keypair Generated\n")
	sb.WriteString("=========================\n\n")
	sb.WriteString(fmt.Sprintf("Fingerprint: %s\n", result["fingerprint"]))
	sb.WriteString(fmt.Sprintf("Private Key: %s\n", result["private_key_path"]))
	sb.WriteString(fmt.Sprintf("Public Key:  %s\n", result["public_key_path"]))
	sb.WriteString("\nIMPORTANT:\n")
	sb.WriteString("  - Keep the private key SECURE\n")
	sb.WriteString("  - Never commit the private key to version control\n")
	sb.WriteString("  - The public key can be shared for verification\n")
	sb.WriteString("\nNext Steps:\n")
	sb.WriteString("  Run 'package_sign_all' to sign all package manifests\n")

	return &tools.Result{
		Success: true,
		Message: sb.String(),
		Data:    result,
	}, nil
}

// SignAllTool signs all unsigned package manifests
type SignAllTool struct{}

func (t *SignAllTool) Name() string { return "package_sign_all" }

func (t *SignAllTool) Description() string {
	return "Sign all unsigned package manifests with the platform signing key. Skips already-signed manifests unless force=true."
}

func (t *SignAllTool) Parameters() map[string]any {
	return map[string]any{
		"type": "object",
		"properties": map[string]any{
			"force": map[string]any{
				"type":        "boolean",
				"description": "Re-sign even if already signed",
				"default":     false,
			},
			"dry_run": map[string]any{
				"type":        "boolean",
				"description": "Show what would be signed without actually signing",
				"default":     false,
			},
		},
	}
}

func (t *SignAllTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category:       tools.CategoryPackages,
		RequiresDocker: true,
		RequiresAPI:    false,
	}
}

func (t *SignAllTool) Execute(args map[string]any) (*tools.Result, error) {
	force, _ := args["force"].(bool)
	dryRun, _ := args["dry_run"].(bool)

	forceFlag := ""
	if force {
		forceFlag = "--force"
	}
	dryRunFlag := ""
	if dryRun {
		dryRunFlag = "--dry-run"
	}

	cmdArgs := []string{"exec", "laborforge-dev-api-1", "python", "-m", "modules.scripts.sign_all_packages"}
	if forceFlag != "" {
		cmdArgs = append(cmdArgs, forceFlag)
	}
	if dryRunFlag != "" {
		cmdArgs = append(cmdArgs, dryRunFlag)
	}

	cmd := executil.Command("docker", cmdArgs...)
	output, err := cmd.CombinedOutput()
	if err != nil {
		// Check if it's just a non-zero exit (which the script uses for errors)
		outputStr := string(output)
		if strings.Contains(outputStr, "ERROR:") {
			return &tools.Result{
				Success: false,
				Error:   outputStr,
			}, nil
		}
		return &tools.Result{
			Success: false,
			Error:   fmt.Sprintf("Failed to sign packages: %v\nOutput: %s", err, outputStr),
		}, nil
	}

	outputStr := string(output)
	success := !strings.Contains(outputStr, "ERROR:")

	return &tools.Result{
		Success: success,
		Message: outputStr,
	}, nil
}

// SignManifestTool signs a specific package manifest
type SignManifestTool struct{}

func (t *SignManifestTool) Name() string { return "package_sign_manifest" }

func (t *SignManifestTool) Description() string {
	return "Sign a specific package manifest. Use for signing individual packages during development."
}

func (t *SignManifestTool) Parameters() map[string]any {
	return map[string]any{
		"type": "object",
		"properties": map[string]any{
			"manifest_path": map[string]any{
				"type":        "string",
				"description": "Path to manifest.json file (relative to imports/packages/)",
			},
		},
		"required": []string{"manifest_path"},
	}
}

func (t *SignManifestTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category:       tools.CategoryPackages,
		RequiresDocker: true,
		RequiresAPI:    false,
	}
}

func (t *SignManifestTool) Execute(args map[string]any) (*tools.Result, error) {
	manifestPath, ok := args["manifest_path"].(string)
	if !ok || manifestPath == "" {
		return &tools.Result{
			Success: false,
			Error:   "manifest_path is required",
		}, nil
	}

	script := fmt.Sprintf(`
import json
import sys
from pathlib import Path

project_root = Path('/app')
manifest_path = project_root / 'imports' / 'packages' / '%s'

if not manifest_path.exists():
    # Try as absolute path
    manifest_path = Path('%s')
    if not manifest_path.exists():
        print(json.dumps({'success': False, 'error': f'Manifest not found: {manifest_path}'}))
        sys.exit(0)

private_key_path = project_root / 'keys' / 'manifest_private.pem'
if not private_key_path.exists():
    print(json.dumps({'success': False, 'error': 'Signing key not found. Run package_generate_keys first.'}))
    sys.exit(0)

try:
    from modules.import_package.signature_verifier import ManifestSigner
    signer = ManifestSigner(private_key_path)
    signer.sign_manifest(manifest_path, signer_name='LaborForge Platform <platform@laborforge.com>')
    print(json.dumps({
        'success': True,
        'manifest_path': str(manifest_path),
        'fingerprint': signer.get_key_fingerprint(),
    }))
except Exception as e:
    print(json.dumps({'success': False, 'error': str(e)}))
`, manifestPath, manifestPath)

	cmd := executil.Command("docker", "exec", "laborforge-dev-api-1", "python", "-c", script)
	output, err := cmd.Output()
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   fmt.Sprintf("Failed to sign manifest: %v", err),
		}, nil
	}

	var result map[string]any
	if err := json.Unmarshal(output, &result); err != nil {
		return &tools.Result{
			Success: false,
			Error:   fmt.Sprintf("Failed to parse response: %v", err),
		}, nil
	}

	success, _ := result["success"].(bool)
	if !success {
		errMsg, _ := result["error"].(string)
		return &tools.Result{
			Success: false,
			Error:   errMsg,
		}, nil
	}

	return &tools.Result{
		Success: true,
		Message: fmt.Sprintf("Signed manifest: %s\nFingerprint: %s", result["manifest_path"], result["fingerprint"]),
		Data:    result,
	}, nil
}

// VerifyManifestTool verifies a package manifest signature
type VerifyManifestTool struct{}

func (t *VerifyManifestTool) Name() string { return "package_verify_manifest" }

func (t *VerifyManifestTool) Description() string {
	return "Verify the signature on a package manifest. Returns whether the signature is valid and signer metadata."
}

func (t *VerifyManifestTool) Parameters() map[string]any {
	return map[string]any{
		"type": "object",
		"properties": map[string]any{
			"manifest_path": map[string]any{
				"type":        "string",
				"description": "Path to manifest.json file (relative to imports/packages/)",
			},
		},
		"required": []string{"manifest_path"},
	}
}

func (t *VerifyManifestTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category:       tools.CategoryPackages,
		RequiresDocker: true,
		RequiresAPI:    false,
	}
}

func (t *VerifyManifestTool) Execute(args map[string]any) (*tools.Result, error) {
	manifestPath, ok := args["manifest_path"].(string)
	if !ok || manifestPath == "" {
		return &tools.Result{
			Success: false,
			Error:   "manifest_path is required",
		}, nil
	}

	script := fmt.Sprintf(`
import json
import sys
from pathlib import Path

project_root = Path('/app')
manifest_path = project_root / 'imports' / 'packages' / '%s'

if not manifest_path.exists():
    manifest_path = Path('%s')
    if not manifest_path.exists():
        print(json.dumps({'success': False, 'error': f'Manifest not found: {manifest_path}'}))
        sys.exit(0)

public_key_path = project_root / 'keys' / 'manifest_public.pem'
if not public_key_path.exists():
    print(json.dumps({'success': False, 'error': 'Public key not found. Cannot verify signatures.'}))
    sys.exit(0)

try:
    from modules.import_package.signature_verifier import ManifestSignatureVerifier
    verifier = ManifestSignatureVerifier(public_key_path=public_key_path)
    is_valid, error = verifier.verify_manifest(manifest_path)

    with open(manifest_path, 'r') as f:
        manifest = json.load(f)

    signer_info = verifier.get_signer_info(manifest)

    print(json.dumps({
        'success': True,
        'is_valid': is_valid,
        'error': error,
        'manifest_path': str(manifest_path),
        'signer_info': signer_info,
        'has_signature': 'signature' in manifest,
    }))
except Exception as e:
    print(json.dumps({'success': False, 'error': str(e)}))
`, manifestPath, manifestPath)

	cmd := executil.Command("docker", "exec", "laborforge-dev-api-1", "python", "-c", script)
	output, err := cmd.Output()
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   fmt.Sprintf("Failed to verify manifest: %v", err),
		}, nil
	}

	var result map[string]any
	if err := json.Unmarshal(output, &result); err != nil {
		return &tools.Result{
			Success: false,
			Error:   fmt.Sprintf("Failed to parse response: %v", err),
		}, nil
	}

	success, _ := result["success"].(bool)
	if !success {
		errMsg, _ := result["error"].(string)
		return &tools.Result{
			Success: false,
			Error:   errMsg,
		}, nil
	}

	isValid, _ := result["is_valid"].(bool)
	var sb strings.Builder
	sb.WriteString("Manifest Verification\n")
	sb.WriteString("=====================\n\n")
	sb.WriteString(fmt.Sprintf("Path: %s\n", result["manifest_path"]))

	if hasSig, _ := result["has_signature"].(bool); !hasSig {
		sb.WriteString("Status: UNSIGNED\n")
	} else if isValid {
		sb.WriteString("Status: VALID\n")
		if signerInfo, ok := result["signer_info"].(map[string]any); ok {
			if signer, ok := signerInfo["signer"].(string); ok {
				sb.WriteString(fmt.Sprintf("Signer: %s\n", signer))
			}
			if signedAt, ok := signerInfo["signed_at"].(string); ok {
				sb.WriteString(fmt.Sprintf("Signed At: %s\n", signedAt))
			}
			if fp, ok := signerInfo["key_fingerprint"].(string); ok {
				sb.WriteString(fmt.Sprintf("Key Fingerprint: %s\n", fp))
			}
		}
	} else {
		sb.WriteString("Status: INVALID\n")
		if errMsg, ok := result["error"].(string); ok && errMsg != "" {
			sb.WriteString(fmt.Sprintf("Error: %s\n", errMsg))
		}
	}

	return &tools.Result{
		Success: isValid,
		Message: sb.String(),
		Data:    result,
	}, nil
}

// AuditRecoverTool audits package signatures and optionally recovers by re-signing.
type AuditRecoverTool struct{}

func (t *AuditRecoverTool) Name() string { return "package_audit_recover" }

func (t *AuditRecoverTool) Description() string {
	return "Audit all package manifests for signature health (valid/unsigned/invalid) and optionally recover by re-signing unsigned or invalid manifests."
}

func (t *AuditRecoverTool) Parameters() map[string]any {
	return map[string]any{
		"type": "object",
		"properties": map[string]any{
			"recover": map[string]any{
				"type":        "boolean",
				"description": "If true, re-sign unsigned/invalid manifests using the platform signing key",
				"default":     false,
			},
			"dry_run": map[string]any{
				"type":        "boolean",
				"description": "If true, report what would be recovered without modifying files",
				"default":     true,
			},
			"path_prefix": map[string]any{
				"type":        "string",
				"description": "Optional relative path under imports/packages/ to scope audit (e.g., 'agents/uncertain-eric')",
			},
		},
	}
}

func (t *AuditRecoverTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category:       tools.CategoryPackages,
		RequiresDocker: true,
		RequiresAPI:    false,
		Dangerous:      true, // Can mutate manifests when recover=true and dry_run=false
	}
}

func (t *AuditRecoverTool) Execute(args map[string]any) (*tools.Result, error) {
	recoverMode, _ := args["recover"].(bool)
	dryRun, hasDryRun := args["dry_run"].(bool)
	if !hasDryRun {
		dryRun = true
	}
	pathPrefix, _ := args["path_prefix"].(string)
	pythonBool := func(v bool) string {
		if v {
			return "True"
		}
		return "False"
	}

	script := fmt.Sprintf(`
import json
from pathlib import Path

recover_mode = %s
dry_run = %s
path_prefix = %s

project_root = Path('/app')
packages_dir = project_root / 'imports' / 'packages'
private_key_path = project_root / 'keys' / 'manifest_private.pem'
public_key_path = project_root / 'keys' / 'manifest_public.pem'

result = {
    'recover_mode': recover_mode,
    'dry_run': dry_run,
    'path_prefix': path_prefix,
    'keys': {
        'private_key_exists': private_key_path.exists(),
        'public_key_exists': public_key_path.exists(),
    },
    'counts': {
        'total': 0,
        'valid': 0,
        'unsigned': 0,
        'invalid': 0,
        'error': 0,
        'recovered': 0,
        'would_recover': 0,
        'recovery_failed': 0,
    },
    'findings': [],
}

signer = None
verifier = None
try:
    from modules.import_package.signature_verifier import ManifestSigner, ManifestSignatureVerifier
    if public_key_path.exists():
        verifier = ManifestSignatureVerifier(public_key_path=public_key_path)
        result['keys']['fingerprint'] = verifier.get_key_fingerprint()
    if recover_mode and private_key_path.exists():
        signer = ManifestSigner(private_key_path)
except Exception as e:
    result['keys']['error'] = str(e)

scan_root = packages_dir
if path_prefix:
    scan_root = packages_dir / path_prefix

if scan_root.exists():
    manifests = [p for p in scan_root.rglob('manifest.json') if not any(part.startswith('_') or part.startswith('.') for part in p.parts)]
else:
    manifests = []

for manifest_path in sorted(manifests):
    rel_path = str(manifest_path.relative_to(packages_dir)).replace('\\\\', '/')
    entry = {'path': rel_path, 'status': 'error'}
    result['counts']['total'] += 1

    try:
        with open(manifest_path, 'r', encoding='utf-8') as f:
            manifest = json.load(f)
    except Exception as e:
        entry['status'] = 'error'
        entry['error'] = f'json_load_failed: {e}'
        result['counts']['error'] += 1
        result['findings'].append(entry)
        continue

    has_signature = 'signature' in manifest
    if not has_signature:
        entry['status'] = 'unsigned'
        result['counts']['unsigned'] += 1
    else:
        if verifier is None:
            entry['status'] = 'error'
            entry['error'] = 'public_key_missing_or_verifier_unavailable'
            result['counts']['error'] += 1
        else:
            is_valid, err = verifier.verify_manifest_dict(manifest)
            if is_valid:
                entry['status'] = 'valid'
                result['counts']['valid'] += 1
            else:
                entry['status'] = 'invalid'
                entry['error'] = err
                result['counts']['invalid'] += 1

    needs_recovery = entry['status'] in ('unsigned', 'invalid')
    if recover_mode and needs_recovery:
        if signer is None:
            entry['recovery'] = 'failed'
            entry['recovery_error'] = 'private_key_missing_or_signer_unavailable'
            result['counts']['recovery_failed'] += 1
        elif dry_run:
            entry['recovery'] = 'would_recover'
            result['counts']['would_recover'] += 1
        else:
            try:
                signer.sign_manifest(manifest_path, signer_name='LaborForge Platform <platform@laborforge.com>')
                if verifier is not None:
                    with open(manifest_path, 'r', encoding='utf-8') as f:
                        resigned = json.load(f)
                    is_valid, err = verifier.verify_manifest_dict(resigned)
                    if not is_valid:
                        raise RuntimeError(f'resigned_verification_failed: {err}')
                entry['recovery'] = 'recovered'
                result['counts']['recovered'] += 1
            except Exception as e:
                entry['recovery'] = 'failed'
                entry['recovery_error'] = str(e)
                result['counts']['recovery_failed'] += 1

    result['findings'].append(entry)

result['ok'] = result['counts']['invalid'] == 0 and result['counts']['unsigned'] == 0 and result['counts']['error'] == 0
print(json.dumps(result))
`,
		pythonBool(recoverMode),
		pythonBool(dryRun),
		strconv.Quote(pathPrefix),
	)

	cmd := executil.Command("docker", "exec", "laborforge-dev-api-1", "python", "-c", script)
	output, err := cmd.Output()
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   fmt.Sprintf("Failed to audit package signatures: %v", err),
		}, nil
	}

	var result map[string]any
	if err := json.Unmarshal(output, &result); err != nil {
		return &tools.Result{
			Success: false,
			Error:   fmt.Sprintf("Failed to parse response: %v", err),
		}, nil
	}

	counts, _ := result["counts"].(map[string]any)
	getCount := func(key string) int {
		v, ok := counts[key]
		if !ok {
			return 0
		}
		n, ok := v.(float64)
		if !ok {
			return 0
		}
		return int(n)
	}
	total := getCount("total")
	valid := getCount("valid")
	unsigned := getCount("unsigned")
	invalid := getCount("invalid")
	errors := getCount("error")
	recovered := getCount("recovered")
	wouldRecover := getCount("would_recover")
	recoveryFailed := getCount("recovery_failed")

	var sb strings.Builder
	sb.WriteString("Package Signature Audit")
	if recoverMode {
		sb.WriteString(" + Recovery")
	}
	sb.WriteString("\n==============================\n\n")
	sb.WriteString(fmt.Sprintf("Total:    %d\n", total))
	sb.WriteString(fmt.Sprintf("Valid:    %d\n", valid))
	sb.WriteString(fmt.Sprintf("Unsigned: %d\n", unsigned))
	sb.WriteString(fmt.Sprintf("Invalid:  %d\n", invalid))
	sb.WriteString(fmt.Sprintf("Errors:   %d\n", errors))
	if recoverMode {
		if dryRun {
			sb.WriteString(fmt.Sprintf("Would Recover: %d\n", wouldRecover))
		} else {
			sb.WriteString(fmt.Sprintf("Recovered:     %d\n", recovered))
		}
		if recoveryFailed > 0 {
			sb.WriteString(fmt.Sprintf("Recovery Fail: %d\n", recoveryFailed))
		}
	}

	ok, _ := result["ok"].(bool)
	success := ok && (!recoverMode || recoveryFailed == 0)
	if success {
		sb.WriteString("\nStatus: HEALTHY\n")
	} else {
		sb.WriteString("\nStatus: ACTION REQUIRED\n")
		if !recoverMode {
			sb.WriteString("Hint: run with {\"recover\": true, \"dry_run\": true} first.\n")
		}
	}

	return &tools.Result{
		Success: success,
		Message: sb.String(),
		Data:    result,
	}, nil
}
