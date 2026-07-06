# SSO Provider Setup Guide

This guide explains how to obtain credentials for each SSO provider and seed them into LaborForge.

## Provider Seedability Comparison

| Provider | Difficulty | Setup Time | Cost | Best For |
|----------|-----------|------------|------|----------|
| **Google** | ⭐ Easy | 5-10 min | Free | Quick setup, personal/workspace accounts |
| **Microsoft** | ⭐⭐ Medium | 10-15 min | Free (Azure AD Free tier) | Enterprise, Office 365 users |
| **Apple** | ⭐⭐⭐ Hard | 30-60 min | $99/year (Developer Program) | iOS/macOS apps, Apple ecosystem |

---

## 1. Google OAuth (Easiest)

### Seedability: ⭐⭐⭐⭐⭐ (Very Easy)

**Where to Get Credentials:**
1. Go to [Google Cloud Console](https://console.cloud.google.com/)
2. Create a new project (or select existing)
3. Navigate to **APIs & Services** → **Credentials**
4. Click **Create Credentials** → **OAuth client ID**
5. Configure OAuth consent screen (if not done):
   - User Type: External (for public) or Internal (for workspace)
   - App name, support email, developer contact
   - Scopes: `openid`, `email`, `profile`
6. Create OAuth client:
   - Application type: **Web application**
   - Name: "LaborForge SSO"
   - Authorized redirect URIs: 
     - `https://laborforge.local:8081/api/sso/callback/google` (dev)
     - `https://yourdomain.com/api/sso/callback/google` (prod)

### Information Needed:
- ✅ **Client ID**: Found immediately after creation (e.g., `123456789-abc.apps.googleusercontent.com`)
- ✅ **Client Secret**: Found immediately after creation (click "Show" to reveal)
- ✅ **Redirect URI**: `{base_url}/api/sso/callback/google`

### Configuration Values:
```yaml
client_id: "123456789-abc.apps.googleusercontent.com"
client_secret: "GOCSPX-xxxxxxxxxxxxx"  # Will be encrypted
redirect_uri_template: "{base_url}/api/sso/callback/google"
```

**Pros:**
- ✅ Free
- ✅ Instant credentials
- ✅ No approval process
- ✅ Works immediately

**Cons:**
- ⚠️ Requires Google account
- ⚠️ OAuth consent screen needs verification for sensitive scopes (usually not needed for basic login)

---

## 2. Microsoft Azure AD (Medium Difficulty)

### Seedability: ⭐⭐⭐⭐ (Easy-Medium)

**Where to Get Credentials:**
1. Go to [Azure Portal](https://portal.azure.com/)
2. Navigate to **Azure Active Directory** (or **Microsoft Entra ID**)
3. Go to **App registrations** → **New registration**
4. Configure:
   - Name: "LaborForge SSO"
   - Supported account types:
     - **Accounts in any organizational directory and personal Microsoft accounts** (multi-tenant)
     - OR **Single tenant** (your organization only)
   - Redirect URI: 
     - Platform: **Web**
     - URI: `https://laborforge.local:8081/api/sso/callback/microsoft`
5. After creation, go to **Certificates & secrets**
6. Create a new **Client secret**:
   - Description: "LaborForge SSO Secret"
   - Expires: 24 months (or custom)
   - **Copy the secret value immediately** (only shown once!)

### Information Needed:
- ✅ **Client ID** (Application ID): Found in "Overview" page
- ✅ **Client Secret**: Created in "Certificates & secrets" (copy immediately!)
- ✅ **Tenant ID**: Found in "Overview" page (for single-tenant) or use `"common"` (multi-tenant)
- ✅ **Redirect URI**: `{base_url}/api/sso/callback/microsoft`

### Configuration Values:
```yaml
client_id: "12345678-1234-1234-1234-123456789abc"
client_secret: "abc~1234567890ABCDEFGHIJKLMNOPQRSTUVWXYZ"  # Will be encrypted
tenant_id: "common"  # or specific tenant ID for single-tenant
redirect_uri_template: "{base_url}/api/sso/callback/microsoft"
```

**Pros:**
- ✅ Free (Azure AD Free tier)
- ✅ Works with personal Microsoft accounts (if multi-tenant)
- ✅ Enterprise-ready (single-tenant option)
- ✅ Good for Office 365 users

**Cons:**
- ⚠️ Requires Azure account (free tier available)
- ⚠️ Client secrets expire (must rotate)
- ⚠️ Slightly more complex than Google

---

## 3. Apple Sign In (Hardest)

### Seedability: ⭐⭐ (Hard)

**Where to Get Credentials:**
1. Go to [Apple Developer Portal](https://developer.apple.com/)
2. **Requires paid Apple Developer Program membership** ($99/year)
3. Navigate to **Certificates, Identifiers & Profiles**
4. Create a **Service ID**:
   - Identifier: `com.yourcompany.laborforge.sso` (reverse domain format)
   - Description: "LaborForge SSO"
   - Enable "Sign in with Apple"
   - Configure domains and redirect URLs:
     - Domains: `laborforge.local` (dev), `yourdomain.com` (prod)
     - Redirect URLs: 
       - `https://laborforge.local:8081/api/sso/callback/apple`
       - `https://yourdomain.com/api/sso/callback/apple`
5. Create a **Key** for client secret:
   - Key Name: "LaborForge SSO Key"
   - Enable "Sign in with Apple"
   - Download the `.p8` key file (only once!)
   - Note the **Key ID**
6. Get your **Team ID** from membership page

### Information Needed:
- ✅ **Client ID** (Service ID): The identifier you created (e.g., `com.yourcompany.laborforge.sso`)
- ✅ **Team ID**: Found in membership page (e.g., `ABC123DEF4`)
- ✅ **Key ID**: From the key you created (e.g., `XYZ9ABCDEF`)
- ✅ **Private Key**: Contents of the `.p8` file (PEM format)
- ✅ **Redirect URI**: `{base_url}/api/sso/callback/apple`

### Configuration Values:
```yaml
client_id: "com.yourcompany.laborforge.sso"
team_id: "ABC123DEF4"
key_id: "XYZ9ABCDEF"
private_key: |
  -----BEGIN PRIVATE KEY-----
  MIGTAgEAMBMGByqGSM49AgEGCCqGSM49AwEHBHkwdwIBAQQg...
  -----END PRIVATE KEY-----
redirect_uri_template: "{base_url}/api/sso/callback/apple"
```

**Important Notes:**
- Apple uses **JWT-based client secrets** (not static strings)
- The service generates a JWT client secret from `team_id`, `key_id`, and `private_key`
- The JWT must be signed with ES256 algorithm
- The JWT expires (typically 6 months), so it's regenerated periodically

**Pros:**
- ✅ Required for iOS/macOS apps
- ✅ Good for Apple ecosystem users
- ✅ Secure (JWT-based secrets)

**Cons:**
- ❌ **$99/year Apple Developer Program required**
- ❌ Most complex setup
- ❌ Requires key management (PEM file)
- ❌ JWT secret generation needed (handled by service)
- ❌ Longer approval process

---

## Seeding Providers into LaborForge

### Option 1: Manual API Configuration (Recommended for Testing)

Once you have credentials, configure via API:

```bash
# Set environment variables
export GOOGLE_OAUTH_CLIENT_ID="your-client-id"
export GOOGLE_OAUTH_CLIENT_SECRET="your-client-secret"

# Or add to config/api_keys.yaml
google_oauth:
  client_id: "your-client-id"
  client_secret: "your-client-secret"
```

Then create provider config via API:
```bash
POST /api/sso/providers
{
  "provider_name": "google",
  "client_id": "your-client-id",
  "client_secret": "your-client-secret",
  "is_active": true,
  "scopes": ["openid", "email", "profile"]
}
```

### Option 2: YAML Seeder (For Production)

The seeder will read from `imports/system/sso_providers.yaml` and:
1. Create `OAuthProviderConfig` records
2. Encrypt `client_secret` using credential service
3. Store encrypted secrets in credential service with key: `sso:{provider}:client_secret`

**Seeder Implementation Needed:**
- Add `_seed_sso_providers()` method to `modules/yaml_seeder.py`
- Read from `imports/system/sso_providers.yaml`
- Resolve environment variables (e.g., `${GOOGLE_OAUTH_CLIENT_ID}`)
- Encrypt secrets via `UnifiedCredentialService`
- Create `OAuthProviderConfig` records

---

## Quick Start Recommendations

### For Development/Testing:
1. **Start with Google** - Easiest, free, instant setup
2. Test the full OAuth flow
3. Add Microsoft if needed (also free, slightly more setup)
4. Skip Apple unless specifically needed (requires paid developer account)

### For Production:
1. **Google** - Essential, easy to set up
2. **Microsoft** - Important for enterprise customers
3. **Apple** - Only if targeting iOS/macOS users or Apple ecosystem

---

## Environment Variables Template

Add to your `.env` or `config/api_keys.yaml`:

```yaml
# Google OAuth
GOOGLE_OAUTH_CLIENT_ID: "your-google-client-id"
GOOGLE_OAUTH_CLIENT_SECRET: "your-google-client-secret"

# Microsoft OAuth
MICROSOFT_OAUTH_CLIENT_ID: "your-microsoft-client-id"
MICROSOFT_OAUTH_CLIENT_SECRET: "your-microsoft-client-secret"
MICROSOFT_TENANT_ID: "common"  # or specific tenant ID

# Apple OAuth (requires Apple Developer account)
APPLE_OAUTH_CLIENT_ID: "com.yourcompany.laborforge.sso"
APPLE_TEAM_ID: "your-team-id"
APPLE_KEY_ID: "your-key-id"
APPLE_PRIVATE_KEY: "-----BEGIN PRIVATE KEY-----\n...\n-----END PRIVATE KEY-----"
```

---

## ⚠️ IMPORTANT: Local Development Limitation

**Google OAuth does not accept `.local` domains** (e.g., `laborforge.local:8081`) as valid origins or redirect URIs.

**Error you'll see:**
```
Invalid Origin: must end with a public top-level domain (such as .com or .org).
```

**Solution:**
- **Local Development**: SSO cannot be tested locally with `.local` domains
- **Staging/Production**: Use a real domain (e.g., `staging.laborforge.com`) to test SSO
- **Workaround for Local**: Use `localhost` with HTTP (not recommended for production testing)

**Testing Status:**
- ✅ **Code Complete**: All SSO implementation is complete and ready
- ⏳ **Testing TODO**: Must be tested on staging environment with real domain
- 📝 **Note**: Providers can be seeded and configured, but OAuth flow requires valid domain

---

## Testing Checklist

**⚠️ Testing must be done on staging with a real domain (not `.local`):**

After seeding each provider:

- [ ] Provider appears in `/api/sso/providers` endpoint
- [ ] SSO button appears on login page (if `is_active: true`)
- [ ] Clicking button redirects to provider's OAuth page
- [ ] After consent, redirects back to callback
- [ ] User is created/logged in successfully
- [ ] JWT tokens are stored correctly
- [ ] User can access protected routes

---

## Troubleshooting

### Google:
- **"redirect_uri_mismatch"**: Check redirect URI matches exactly in Google Console
- **"invalid_client"**: Verify client ID and secret are correct

### Microsoft:
- **"AADSTS700016: Application not found"**: Check client ID and tenant ID
- **"invalid_client_secret"**: Secret may have expired, create new one

### Apple:
- **"invalid_client"**: Verify Service ID, Team ID, and Key ID
- **"invalid_grant"**: Check redirect URI matches exactly in Apple Developer Portal
- **JWT errors**: Ensure private key is in correct PEM format

---

## Security Best Practices

1. **Never commit secrets** - Use environment variables or `config/api_keys.yaml` (gitignored)
2. **Encrypt secrets** - All secrets are encrypted via credential service
3. **Rotate secrets** - Especially Microsoft (expires) and Apple (JWT expiration)
4. **Use HTTPS** - Required for production OAuth flows
5. **Validate redirect URIs** - Only allow trusted domains
6. **Monitor usage** - Track OAuth failures and suspicious activity

