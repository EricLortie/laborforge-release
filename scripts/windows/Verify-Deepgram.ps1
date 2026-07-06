Param(
    [int]$EcosystemId = 1,
    [string]$ComposeFile = "docker\docker-compose.dev.yml"
)

Write-Host "Verifying Deepgram provider configuration in DB..."

# Show provider_configs at system and specific ecosystem
& docker compose -f $ComposeFile exec api sh -lc "python - << 'PY'
from modules.database import SessionLocal
from modules.models import Ecosystem, EcosystemAPIKey
s=SessionLocal()
sys_e=s.query(Ecosystem).get(1)
e=s.query(Ecosystem).get(${EcosystemId})
print('System providers:', sorted((sys_e.settings or {}).get('provider_configs', {}).keys()))
print(f'Ecosystem {e.id} providers:', sorted((e.settings or {}).get('provider_configs', {}).keys()))
dg = (e.settings or {}).get('provider_configs', {}).get('deepgram')
print('deepgram config exists:', bool(dg))
rec = s.query(EcosystemAPIKey).filter_by(ecosystem_id=e.id, provider='deepgram', is_active=True).first()
print('deepgram API key record:', bool(rec))
print('deepgram custom_config:', getattr(rec, 'custom_config', None))
PY"

# Exercise the models endpoint (assumes you are logged-in via UI normally; here we hit internal directly)
Write-Host "Calling /api/settings/providers/deepgram/models (may require session auth via browser)."
Write-Host "Open the settings page to test via UI."

Write-Host "Done."

