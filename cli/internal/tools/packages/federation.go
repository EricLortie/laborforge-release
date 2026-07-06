// Package packages provides tools for managing LaborForge package signing and security.
//
// Federation-Aware Signing:
//   - Each federated instance maintains its own signing keypair
//   - Instance public keys are exchanged during federation handshake
//   - Packages from federated instances are verified using their public key
//   - Trust is established through the federation protocol
package packages

import (
	"encoding/json"
	"fmt"
	"strings"

	"github.com/laborforge/cli/internal/executil"

	"github.com/laborforge/cli/internal/tools"
)

// FederationKeysTool manages signing keys for federated instances
type FederationKeysTool struct{}

func (t *FederationKeysTool) Name() string { return "package_federation_keys" }

func (t *FederationKeysTool) Description() string {
	return "Manage federation signing keys. Lists trusted federated instance public keys and allows importing/exporting keys for federation trust."
}

func (t *FederationKeysTool) Parameters() map[string]any {
	return map[string]any{
		"type": "object",
		"properties": map[string]any{
			"action": map[string]any{
				"type":        "string",
				"description": "Action to perform: list, export, import, trust, revoke",
				"enum":        []string{"list", "export", "import", "trust", "revoke"},
				"default":     "list",
			},
			"instance_id": map[string]any{
				"type":        "string",
				"description": "Instance ID for import/trust/revoke actions",
			},
			"public_key": map[string]any{
				"type":        "string",
				"description": "PEM-encoded public key for import action",
			},
		},
	}
}

func (t *FederationKeysTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category:       tools.CategoryPackages,
		RequiresDocker: true,
		RequiresAPI:    true, // Needs database access for federation data
	}
}

func (t *FederationKeysTool) Execute(args map[string]any) (*tools.Result, error) {
	action, _ := args["action"].(string)
	if action == "" {
		action = "list"
	}

	instanceID, _ := args["instance_id"].(string)
	publicKey, _ := args["public_key"].(string)

	script := fmt.Sprintf(`
import json
import sys
from pathlib import Path

project_root = Path('/app')
keys_dir = project_root / 'keys'
federation_keys_dir = keys_dir / 'federation'

action = '%s'
instance_id = '%s'
public_key = '''%s'''

result = {
    'success': True,
    'action': action,
    'data': None,
    'error': None,
}

try:
    federation_keys_dir.mkdir(parents=True, exist_ok=True)

    if action == 'list':
        # List all trusted federation keys
        trusted_keys = []
        for key_file in federation_keys_dir.glob('*.pem'):
            instance = key_file.stem
            with open(key_file, 'r') as f:
                key_content = f.read()

            # Get fingerprint
            from modules.import_package.signature_verifier import ManifestSignatureVerifier
            try:
                verifier = ManifestSignatureVerifier(public_key_path=key_file)
                fingerprint = verifier.get_key_fingerprint()
            except:
                fingerprint = 'unknown'

            trusted_keys.append({
                'instance_id': instance,
                'fingerprint': fingerprint,
                'key_path': str(key_file),
            })
        result['data'] = {'trusted_keys': trusted_keys}

    elif action == 'export':
        # Export our public key for federation
        local_public_key = keys_dir / 'manifest_public.pem'
        if not local_public_key.exists():
            result['success'] = False
            result['error'] = 'Local signing key not found. Run package_generate_keys first.'
        else:
            with open(local_public_key, 'r') as f:
                key_content = f.read()

            from modules.import_package.signature_verifier import ManifestSignatureVerifier
            verifier = ManifestSignatureVerifier(public_key_path=local_public_key)
            fingerprint = verifier.get_key_fingerprint()

            # Get instance ID from database
            from modules.database import SessionLocal
            from modules.models import SystemSettings

            db = SessionLocal()
            try:
                settings = db.query(SystemSettings).first()
                local_instance_id = getattr(settings, 'federation_instance_id', None) or 'local'
            finally:
                db.close()

            result['data'] = {
                'instance_id': local_instance_id,
                'public_key': key_content,
                'fingerprint': fingerprint,
            }

    elif action == 'import':
        # Import a public key from a federated instance
        if not instance_id:
            result['success'] = False
            result['error'] = 'instance_id is required for import'
        elif not public_key:
            result['success'] = False
            result['error'] = 'public_key is required for import'
        else:
            key_path = federation_keys_dir / f'{instance_id}.pem'
            with open(key_path, 'w') as f:
                f.write(public_key)

            # Verify the key is valid
            from modules.import_package.signature_verifier import ManifestSignatureVerifier
            try:
                verifier = ManifestSignatureVerifier(public_key_path=key_path)
                fingerprint = verifier.get_key_fingerprint()
                result['data'] = {
                    'instance_id': instance_id,
                    'fingerprint': fingerprint,
                    'key_path': str(key_path),
                }
            except Exception as e:
                key_path.unlink()  # Remove invalid key
                result['success'] = False
                result['error'] = f'Invalid public key: {e}'

    elif action == 'trust':
        # Mark an instance as trusted (already imported key is sufficient)
        if not instance_id:
            result['success'] = False
            result['error'] = 'instance_id is required'
        else:
            key_path = federation_keys_dir / f'{instance_id}.pem'
            if key_path.exists():
                result['data'] = {
                    'instance_id': instance_id,
                    'status': 'trusted',
                }
            else:
                result['success'] = False
                result['error'] = f'No public key found for instance: {instance_id}'

    elif action == 'revoke':
        # Revoke trust for an instance
        if not instance_id:
            result['success'] = False
            result['error'] = 'instance_id is required'
        else:
            key_path = federation_keys_dir / f'{instance_id}.pem'
            if key_path.exists():
                key_path.unlink()
                result['data'] = {
                    'instance_id': instance_id,
                    'status': 'revoked',
                }
            else:
                result['success'] = False
                result['error'] = f'No public key found for instance: {instance_id}'

except Exception as e:
    result['success'] = False
    result['error'] = str(e)

print(json.dumps(result))
`, action, instanceID, publicKey)

	cmd := executil.Command("docker", "exec", "laborforge-dev-api-1", "python", "-c", script)
	output, err := cmd.Output()
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   fmt.Sprintf("Failed to execute federation keys action: %v", err),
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

	// Format output based on action
	var sb strings.Builder
	data, _ := result["data"].(map[string]any)

	switch action {
	case "list":
		sb.WriteString("Federation Trusted Keys\n")
		sb.WriteString("=======================\n\n")
		if trustedKeys, ok := data["trusted_keys"].([]any); ok {
			if len(trustedKeys) == 0 {
				sb.WriteString("No trusted federation keys configured.\n")
				sb.WriteString("\nUse 'import' action to add keys from federated instances.\n")
			} else {
				for _, key := range trustedKeys {
					if keyMap, ok := key.(map[string]any); ok {
						sb.WriteString(fmt.Sprintf("  Instance: %s\n", keyMap["instance_id"]))
						sb.WriteString(fmt.Sprintf("    Fingerprint: %s\n", keyMap["fingerprint"]))
						sb.WriteString("\n")
					}
				}
			}
		}

	case "export":
		sb.WriteString("Local Instance Public Key\n")
		sb.WriteString("=========================\n\n")
		sb.WriteString(fmt.Sprintf("Instance ID: %s\n", data["instance_id"]))
		sb.WriteString(fmt.Sprintf("Fingerprint: %s\n", data["fingerprint"]))
		sb.WriteString("\nPublic Key (share with federated instances):\n")
		sb.WriteString(fmt.Sprintf("%s\n", data["public_key"]))

	case "import":
		sb.WriteString("Federation Key Imported\n")
		sb.WriteString("=======================\n\n")
		sb.WriteString(fmt.Sprintf("Instance: %s\n", data["instance_id"]))
		sb.WriteString(fmt.Sprintf("Fingerprint: %s\n", data["fingerprint"]))
		sb.WriteString("\nThis instance's packages will now be accepted.\n")

	case "trust":
		sb.WriteString(fmt.Sprintf("Instance %s is now trusted.\n", data["instance_id"]))

	case "revoke":
		sb.WriteString(fmt.Sprintf("Trust revoked for instance %s.\n", data["instance_id"]))
		sb.WriteString("Packages from this instance will no longer be accepted.\n")
	}

	return &tools.Result{
		Success: true,
		Message: sb.String(),
		Data:    result,
	}, nil
}

// VerifyFederatedPackageTool verifies a package from a federated instance
type VerifyFederatedPackageTool struct{}

func (t *VerifyFederatedPackageTool) Name() string { return "package_verify_federated" }

func (t *VerifyFederatedPackageTool) Description() string {
	return "Verify a package manifest from a federated instance. Uses the trusted federation keys to validate the signature."
}

func (t *VerifyFederatedPackageTool) Parameters() map[string]any {
	return map[string]any{
		"type": "object",
		"properties": map[string]any{
			"manifest_path": map[string]any{
				"type":        "string",
				"description": "Path to the manifest.json file",
			},
			"instance_id": map[string]any{
				"type":        "string",
				"description": "Expected instance ID (optional, will be auto-detected from signature)",
			},
		},
		"required": []string{"manifest_path"},
	}
}

func (t *VerifyFederatedPackageTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category:       tools.CategoryPackages,
		RequiresDocker: true,
		RequiresAPI:    false,
	}
}

func (t *VerifyFederatedPackageTool) Execute(args map[string]any) (*tools.Result, error) {
	manifestPath, ok := args["manifest_path"].(string)
	if !ok || manifestPath == "" {
		return &tools.Result{
			Success: false,
			Error:   "manifest_path is required",
		}, nil
	}

	expectedInstanceID, _ := args["instance_id"].(string)

	script := fmt.Sprintf(`
import json
import sys
from pathlib import Path

project_root = Path('/app')
manifest_path = Path('%s')

if not manifest_path.is_absolute():
    manifest_path = project_root / 'imports' / 'packages' / manifest_path

if not manifest_path.exists():
    print(json.dumps({
        'success': False,
        'error': f'Manifest not found: {manifest_path}',
    }))
    sys.exit(0)

expected_instance_id = '%s' if '%s' else None

result = {
    'success': True,
    'is_valid': False,
    'instance_id': None,
    'fingerprint': None,
    'error': None,
}

try:
    with open(manifest_path, 'r') as f:
        manifest = json.load(f)

    if 'signature' not in manifest:
        result['error'] = 'Manifest is not signed'
        print(json.dumps(result))
        sys.exit(0)

    # Try to get instance ID from signature metadata
    sig_data = manifest['signature']
    signer_instance = sig_data.get('instance_id')

    if expected_instance_id and signer_instance and expected_instance_id != signer_instance:
        result['error'] = f'Instance ID mismatch: expected {expected_instance_id}, got {signer_instance}'
        print(json.dumps(result))
        sys.exit(0)

    instance_id = expected_instance_id or signer_instance

    # First try local key
    keys_dir = project_root / 'keys'
    local_public_key = keys_dir / 'manifest_public.pem'

    from modules.import_package.signature_verifier import ManifestSignatureVerifier

    if local_public_key.exists():
        verifier = ManifestSignatureVerifier(public_key_path=local_public_key)
        is_valid, error = verifier.verify_manifest_dict(manifest)
        if is_valid:
            result['is_valid'] = True
            result['instance_id'] = 'local'
            result['fingerprint'] = verifier.get_key_fingerprint()
            print(json.dumps(result))
            sys.exit(0)

    # Try federation keys
    federation_keys_dir = keys_dir / 'federation'
    if federation_keys_dir.exists():
        for key_file in federation_keys_dir.glob('*.pem'):
            verifier = ManifestSignatureVerifier(public_key_path=key_file)
            is_valid, error = verifier.verify_manifest_dict(manifest)
            if is_valid:
                result['is_valid'] = True
                result['instance_id'] = key_file.stem
                result['fingerprint'] = verifier.get_key_fingerprint()
                print(json.dumps(result))
                sys.exit(0)

    result['error'] = 'No trusted key could verify this signature'

except Exception as e:
    result['success'] = False
    result['error'] = str(e)

print(json.dumps(result))
`, manifestPath, expectedInstanceID, expectedInstanceID)

	cmd := executil.Command("docker", "exec", "laborforge-dev-api-1", "python", "-c", script)
	output, err := cmd.Output()
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   fmt.Sprintf("Failed to verify federated package: %v", err),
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
	isValid, _ := result["is_valid"].(bool)

	var sb strings.Builder
	sb.WriteString("Federated Package Verification\n")
	sb.WriteString("===============================\n\n")
	sb.WriteString(fmt.Sprintf("Manifest: %s\n", manifestPath))

	if !success {
		errMsg, _ := result["error"].(string)
		sb.WriteString(fmt.Sprintf("Error: %s\n", errMsg))
		return &tools.Result{
			Success: false,
			Error:   errMsg,
			Message: sb.String(),
			Data:    result,
		}, nil
	}

	if isValid {
		sb.WriteString("Status: VALID\n")
		if instanceID, ok := result["instance_id"].(string); ok {
			sb.WriteString(fmt.Sprintf("Instance: %s\n", instanceID))
		}
		if fingerprint, ok := result["fingerprint"].(string); ok {
			sb.WriteString(fmt.Sprintf("Key Fingerprint: %s\n", fingerprint))
		}
	} else {
		sb.WriteString("Status: INVALID\n")
		if errMsg, ok := result["error"].(string); ok && errMsg != "" {
			sb.WriteString(fmt.Sprintf("Reason: %s\n", errMsg))
		}
	}

	return &tools.Result{
		Success: isValid,
		Message: sb.String(),
		Data:    result,
	}, nil
}
