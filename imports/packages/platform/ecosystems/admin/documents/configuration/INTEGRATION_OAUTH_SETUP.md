# Integration OAuth Setup Guide

This document explains how to configure OAuth integrations for calendar and project management providers in LaborForge.

## Supported Integrations

| Integration | Type | What It Enables |
|-------------|------|-----------------|
| Google Calendar | Calendar | Schedule meetings, view events, manage calendars |
| Microsoft Outlook | Calendar | Access Outlook calendars and events |
| Linear | Project | Track issues, manage projects, update status |
| Jira | Project | Access Jira issues, update tickets, manage workflows |
| GitHub Issues | Project | Manage GitHub issues and projects |

## Quick Setup Guide

### 1. Get OAuth Credentials

**For Google Calendar:**
1. Visit [Google Cloud Console](https://console.cloud.google.com/)
2. Enable Google Calendar API
3. Create OAuth credentials (Web application type)
4. Note your Client ID and Client Secret

**For Linear:**
1. Go to Linear Settings > API > OAuth Applications
2. Create new OAuth application
3. Note your Client ID and Client Secret

### 2. Add to Configuration

Edit `config/api_keys.yaml` and add your credentials:

```yaml
google_calendar:
  client_id: "your-google-client-id"
  client_secret: "your-google-secret"

linear:
  client_id: "your-linear-client-id"
  client_secret: "your-linear-secret"
```

### 3. Run Database Seed

After adding credentials, run the launcher and select "Seed Database" to import them.

### 4. Create Provider in App

In the LaborForge UI:
1. Go to Ecosystem Settings > Integrations
2. Add a new Calendar or Project provider
3. Select the provider type (Google Calendar, Linear, etc.)
4. Click "Connect" to start the OAuth flow

### 5. Complete OAuth Authorization

1. You'll be redirected to the provider's login page
2. Sign in and grant the requested permissions
3. You'll be redirected back to LaborForge
4. The provider is now connected!

## Assigning Integrations to Agents

Once a provider is connected, you can give agents access:

1. Assign the relevant job to the agent:
   - `core-calendar` for calendar access
   - `core-projects` for project management access

2. Create bindings to specify which resources and permissions:
   - Which calendars can the agent access?
   - Can they create events or only read?
   - Which projects can they manage?

## Common Issues

### "OAuth credentials not configured"

The client credentials haven't been imported. Make sure:
1. `config/api_keys.yaml` has the correct credentials
2. You've run the database seed process

### "Provider requires authentication"

The OAuth flow needs to be completed:
1. Go to the provider settings
2. Click "Connect" or "Reconnect"
3. Complete the authorization in the popup

### Token Expired

OAuth tokens expire periodically. To refresh:
1. Use the "Refresh Token" option in provider settings
2. Or disconnect and reconnect if refresh fails

## API Reference

### Calendar Provider OAuth Endpoints

- `GET /api/calendar-providers/{id}/oauth/url` - Get authorization URL
- `POST /api/calendar-providers/{id}/oauth/callback` - Handle OAuth callback
- `POST /api/calendar-providers/{id}/oauth/refresh` - Refresh token
- `DELETE /api/calendar-providers/{id}/oauth` - Disconnect

### Project Provider OAuth Endpoints

- `GET /api/project-providers/{id}/oauth/url` - Get authorization URL
- `POST /api/project-providers/{id}/oauth/callback` - Handle OAuth callback
- `POST /api/project-providers/{id}/oauth/refresh` - Refresh token
- `DELETE /api/project-providers/{id}/oauth` - Disconnect
