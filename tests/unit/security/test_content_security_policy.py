from pathlib import Path

from modules.security.content_security_policy import (
    GA4_SCRIPT_SRC_HOSTS,
    NGINX_FRONTEND_CSP_FILES,
    frontend_nginx_content_security_policy,
    production_api_content_security_policy,
)


def test_frontend_nginx_csp_includes_ga4_script_hosts():
    policy = frontend_nginx_content_security_policy()
    for host in GA4_SCRIPT_SRC_HOSTS:
        assert host in policy


def test_production_api_csp_includes_ga4_script_hosts():
    policy = production_api_content_security_policy()
    for host in GA4_SCRIPT_SRC_HOSTS:
        assert host in policy


def test_nginx_configs_include_ga4_script_hosts():
    repo_root = Path(__file__).resolve().parents[3]
    for rel_path in NGINX_FRONTEND_CSP_FILES:
        text = (repo_root / rel_path).read_text(encoding="utf-8")
        for host in GA4_SCRIPT_SRC_HOSTS:
            assert host in text, f"{rel_path} missing GA4 script host {host}"
