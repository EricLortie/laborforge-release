Param(
    [string]$ComposeFile = "docker\docker-compose.dev.yml"
)

Write-Host "Re-importing provider configs from imports/system/provider_configs.yaml..."

# Show YAML file and Deepgram presence
& docker compose -f $ComposeFile exec api sh -lc "set -e; echo 'YAML path:'; ls -l imports/system/provider_configs.yaml; echo 'Providers in YAML:'; python - << 'PY' 
import yaml
with open('imports/system/provider_configs.yaml','r',encoding='utf-8') as f:
    data=yaml.safe_load(f) or {}
providers=list((data.get('providers') or {}).keys())
print(providers)
print('deepgram' in providers)
PY"

# Run YAMLProviderImporter.import_provider_configs()
& docker compose -f $ComposeFile exec api sh -lc "python - << 'PY'
from modules.yaml_provider_importer import YAMLProviderImporter
from pathlib import Path
imp = YAMLProviderImporter(Path('imports'))
res = imp.import_provider_configs()
print(res)
ok = imp.verify_import()
print('verify_import:', ok)
ok2 = imp.verify_model_capabilities()
print('verify_model_capabilities:', ok2)
PY"

# Show system ecosystem provider names
& docker compose -f $ComposeFile exec api sh -lc "python - << 'PY'
from modules.database import SessionLocal
from modules.models import Ecosystem
s=SessionLocal(); e=s.query(Ecosystem).get(1)
print('System providers:', sorted((e.settings or {}).get('provider_configs', {}).keys()))
PY"

Write-Host "Done."








