# OAuth2 API

## Overview

The OAuth2 API provides comprehensive OAuth2 authentication and authorization functionality for LaborForge. This module implements the OAuth2 2.0 specification with support for authorization code flow, client credentials flow, and token management across multiple ecosystems.

## Key Features

- **OAuth2 2.0 Compliance**: Full implementation of OAuth2 2.0 specification
- **Multiple Grant Types**: Support for authorization code and client credentials flows
- **Token Management**: Secure token generation, validation, and refresh
- **Multi-Tenant Support**: Ecosystem-isolated OAuth2 clients and tokens
- **Security**: Cryptographically secure token generation and validation
- **Client Management**: Dynamic OAuth2 client registration and management

## OAuth2 Flows

### Authorization Code Flow
The primary flow for web applications and mobile apps.

**Flow Steps:**
1. Client redirects user to authorization endpoint
2. User authenticates and authorizes the client
3. Server redirects back with authorization code
4. Client exchanges code for access token
5. Client uses access token for API requests

### Client Credentials Flow
For server-to-server authentication.

**Flow Steps:**
1. Client authenticates with client credentials
2. Server validates credentials and issues access token
3. Client uses access token for API requests

## API Endpoints

### Authorization Endpoints

#### `GET /oauth2/authorize`
Initiate OAuth2 authorization flow.

**Query Parameters:**
- `response_type` (str): Must be "code" for authorization code flow
- `client_id` (str): OAuth2 client identifier
- `redirect_uri` (str): Redirect URI after authorization
- `scope` (str, optional): Requested scopes (space-separated)
- `state` (str, optional): State parameter for CSRF protection

**Response:**
- **Success**: Redirects to login page or authorization page
- **Error**: Returns OAuth2 error response

**Example Request:**
```
GET /oauth2/authorize?response_type=code&client_id=laborforge_oauth2&redirect_uri=https://app.example.com/callback&scope=read write&state=xyz123
```

#### `POST /oauth2/authorize`
Process authorization decision.

**Request Body:**
```json
{
  "client_id": "laborforge_oauth2",
  "redirect_uri": "https://app.example.com/callback",
  "response_type": "code",
  "scope": "read write",
  "state": "xyz123",
  "authorize": true,
  "user_id": 123
}
```

**Response:**
- **Success**: Redirects to client with authorization code
- **Error**: Returns OAuth2 error response

### Token Endpoints

#### `POST /oauth2/token`
Exchange authorization code or client credentials for access token.

**Request Body (Authorization Code):**
```json
{
  "grant_type": "authorization_code",
  "code": "auth_code_12345",
  "redirect_uri": "https://app.example.com/callback",
  "client_id": "laborforge_oauth2",
  "client_secret": "client_secret_xyz"
}
```

**Request Body (Client Credentials):**
```json
{
  "grant_type": "client_credentials",
  "client_id": "laborforge_oauth2",
  "client_secret": "client_secret_xyz",
  "scope": "read write"
}
```

**Response:**
```json
{
  "access_token": "eyJ0eXAiOiJKV1QiLCJhbGciOiJIUzI1NiJ9...",
  "token_type": "Bearer",
  "expires_in": 3600,
  "refresh_token": "refresh_token_12345",
  "scope": "read write"
}
```

#### `POST /oauth2/refresh`
Refresh an access token using refresh token.

**Request Body:**
```json
{
  "grant_type": "refresh_token",
  "refresh_token": "refresh_token_12345",
  "client_id": "laborforge_oauth2",
  "client_secret": "client_secret_xyz"
}
```

**Response:**
```json
{
  "access_token": "eyJ0eXAiOiJKV1QiLCJhbGciOiJIUzI1NiJ9...",
  "token_type": "Bearer",
  "expires_in": 3600,
  "refresh_token": "new_refresh_token_67890"
}
```

### User Information Endpoints

#### `GET /oauth2/userinfo`
Get user information using access token.

**Headers:**
- `Authorization: Bearer <access_token>`

**Response:**
```json
{
  "sub": "user_123",
  "username": "john_doe",
  "email": "john@example.com",
  "full_name": "John Doe",
  "ecosystem_id": 1,
  "scopes": ["read", "write"]
}
```

### Client Management Endpoints

#### `POST /oauth2/clients`
Register a new OAuth2 client.

**Authentication:** Requires superuser privileges

**Request Body:**
```json
{
  "client_name": "My Application",
  "redirect_uris": ["https://app.example.com/callback"],
  "scopes": ["read", "write"],
  "grant_types": ["authorization_code", "client_credentials"],
  "ecosystem_id": 1
}
```

**Response:**
```json
{
  "client_id": "client_abc123",
  "client_secret": "secret_xyz789",
  "client_name": "My Application",
  "redirect_uris": ["https://app.example.com/callback"],
  "scopes": ["read", "write"],
  "grant_types": ["authorization_code", "client_credentials"],
  "created_at": "2024-01-01T10:00:00Z"
}
```

#### `GET /oauth2/clients`
List OAuth2 clients for the current ecosystem.

**Response:**
```json
{
  "clients": [
    {
      "client_id": "client_abc123",
      "client_name": "My Application",
      "redirect_uris": ["https://app.example.com/callback"],
      "scopes": ["read", "write"],
      "grant_types": ["authorization_code"],
      "created_at": "2024-01-01T10:00:00Z",
      "last_used": "2024-01-01T12:00:00Z"
    }
  ]
}
```

## Data Models

### OAuth2Client
OAuth2 client configuration.

**Fields:**
- `client_id` (str): Unique client identifier
- `client_secret` (str): Client secret (hashed)
- `client_name` (str): Human-readable client name
- `redirect_uris` (List[str]): Allowed redirect URIs
- `scopes` (List[str]): Allowed scopes
- `grant_types` (List[str]): Supported grant types
- `ecosystem_id` (int): Associated ecosystem
- `created_at` (datetime): Creation timestamp
- `last_used` (Optional[datetime]): Last usage timestamp

### OAuth2AuthorizationCode
Authorization code for code flow.

**Fields:**
- `code` (str): Authorization code
- `client_id` (str): Client identifier
- `user_id` (int): User identifier
- `redirect_uri` (str): Redirect URI
- `scopes` (List[str]): Granted scopes
- `expires_at` (datetime): Expiration timestamp
- `used` (bool): Whether code has been used

### OAuth2AccessToken
Access token for API authentication.

**Fields:**
- `token` (str): Access token
- `client_id` (str): Client identifier
- `user_id` (Optional[int]): User identifier (null for client credentials)
- `scopes` (List[str]): Token scopes
- `expires_at` (datetime): Expiration timestamp
- `created_at` (datetime): Creation timestamp

### OAuth2RefreshToken
Refresh token for token renewal.

**Fields:**
- `token` (str): Refresh token
- `client_id` (str): Client identifier
- `user_id` (int): User identifier
- `access_token_id` (int): Associated access token ID
- `expires_at` (datetime): Expiration timestamp
- `created_at` (datetime): Creation timestamp

## Scopes

### Available Scopes
- `read`: Read access to user data and resources
- `write`: Write access to user data and resources
- `admin`: Administrative access to system settings
- `ecosystem`: Access to ecosystem-specific resources
- `agents`: Access to agent management and configuration
- `tools`: Access to tool management and configuration

### Scope Combinations
- `read write`: Full read/write access
- `read ecosystem`: Read access to ecosystem resources
- `write agents tools`: Write access to agents and tools
- `admin`: Full administrative access

## Security Features

### Token Security
- **Cryptographic Generation**: Tokens are generated using cryptographically secure methods
- **JWT Signing**: Access tokens are signed JWT tokens
- **Expiration**: All tokens have configurable expiration times
- **Refresh Rotation**: Refresh tokens are rotated on each use
- **Revocation**: Tokens can be revoked immediately

### Client Security
- **Client Secret Hashing**: Client secrets are hashed using secure algorithms
- **Redirect URI Validation**: Strict validation of redirect URIs
- **Scope Validation**: Scopes are validated against client permissions
- **Rate Limiting**: Built-in rate limiting for token endpoints

### CSRF Protection
- **State Parameter**: State parameter for CSRF protection in authorization flow
- **PKCE Support**: Proof Key for Code Exchange support for public clients
- **Nonce Validation**: Nonce validation for additional security

## Error Handling

### OAuth2 Error Responses
All errors follow the OAuth2 specification format:

```json
{
  "error": "invalid_request",
  "error_description": "The request is missing a required parameter",
  "error_uri": "https://docs.example.com/oauth2/errors#invalid_request"
}
```

### Common Error Codes
- `invalid_request`: Missing or invalid request parameters
- `invalid_client`: Client authentication failed
- `invalid_grant`: Invalid authorization grant
- `unauthorized_client`: Client not authorized for grant type
- `unsupported_grant_type`: Grant type not supported
- `invalid_scope`: Requested scope is invalid
- `server_error`: Internal server error

## Usage Examples

### Authorization Code Flow
```python
import requests
import urllib.parse

# Step 1: Redirect user to authorization endpoint
auth_url = "https://api.laborforge.com/oauth2/authorize"
params = {
    "response_type": "code",
    "client_id": "laborforge_oauth2",
    "redirect_uri": "https://app.example.com/callback",
    "scope": "read write",
    "state": "xyz123"
}

auth_url_with_params = f"{auth_url}?{urllib.parse.urlencode(params)}"
# Redirect user to auth_url_with_params

# Step 2: Exchange code for token (after user authorization)
token_response = requests.post("https://api.laborforge.com/oauth2/token", data={
    "grant_type": "authorization_code",
    "code": "auth_code_from_callback",
    "redirect_uri": "https://app.example.com/callback",
    "client_id": "laborforge_oauth2",
    "client_secret": "client_secret_xyz"
})

tokens = token_response.json()
access_token = tokens["access_token"]
```

### Client Credentials Flow
```python
import requests

# Authenticate with client credentials
token_response = requests.post("https://api.laborforge.com/oauth2/token", data={
    "grant_type": "client_credentials",
    "client_id": "laborforge_oauth2",
    "client_secret": "client_secret_xyz",
    "scope": "read write"
})

tokens = token_response.json()
access_token = tokens["access_token"]

# Use access token for API requests
api_response = requests.get("https://api.laborforge.com/api/users", 
    headers={"Authorization": f"Bearer {access_token}"})
```

### Token Refresh
```python
import requests

# Refresh access token
refresh_response = requests.post("https://api.laborforge.com/oauth2/refresh", data={
    "grant_type": "refresh_token",
    "refresh_token": "refresh_token_12345",
    "client_id": "laborforge_oauth2",
    "client_secret": "client_secret_xyz"
})

new_tokens = refresh_response.json()
new_access_token = new_tokens["access_token"]
```

## Configuration

### Environment Variables
- `OAUTH2_CLIENT_SECRET`: Default client secret
- `AUTH_SECRET`: JWT signing secret
- `OAUTH2_AUTHORIZATION_CODE_EXPIRE_MINUTES`: Authorization code expiration (default: 10)
- `OAUTH2_ACCESS_TOKEN_EXPIRE_MINUTES`: Access token expiration (default: 60)

### Database Configuration
The OAuth2 system requires the following database tables:
- `oauth2_clients`: OAuth2 client configurations
- `oauth2_authorization_codes`: Authorization codes
- `oauth2_access_tokens`: Access tokens
- `oauth2_refresh_tokens`: Refresh tokens

## Dependencies

- `fastapi`: Web framework for API endpoints
- `fastapi.security.OAuth2PasswordBearer`: OAuth2 password bearer
- `sqlalchemy.orm.Session`: Database session management
- `modules.database.SessionLocal`: Database connection
- `modules.models`: Database models for OAuth2 entities
- `modules.api.auth`: Authentication utilities
- `jwt`: JSON Web Token handling
- `secrets`: Cryptographically secure token generation
- `datetime`: Date and time handling
