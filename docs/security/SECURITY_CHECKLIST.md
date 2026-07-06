# Production Security Checklist

> **Historical document.** Authored when the platform was MVP-stage.
> Several items below have since been addressed; others may need
> revalidation. The authoritative current references are:
>
> - [`SECURITY.md`](../../SECURITY.md) (repo root) — threat model
>   and dev-vs-prod contract.
> - [`docs/architecture/CREDENTIAL_ARCHITECTURE.md`](../architecture/CREDENTIAL_ARCHITECTURE.md)
>   — credential architecture and trust-domain table.
> - [`docker/env.template`](../../docker/env.template) — every
>   required env var with inline explanations.
>
> Cross-reference with those before treating items here as live work.

Quick reference checklist for production security deployment. For detailed implementation, see [PRODUCTION_SECURITY_HARDENING.md](./PRODUCTION_SECURITY_HARDENING.md).

## Critical — Must Fix Before Production

### Secrets Management
- [x] **`AUTH_SECRET` is no longer hardcoded.** Production compose now
      uses `${AUTH_SECRET:?Required}` — the stack refuses to start if
      it's unset. See [`docker/docker-compose.yml`](../../docker/docker-compose.yml)
      and the rest of the required-secrets in
      [`docker/env.template`](../../docker/env.template).
- [x] **`REFRESH_SECRET` is no longer hardcoded.** Same
      `:?Required` treatment in production compose.
- [ ] **Generate strong values for every secret in the REQUIRED
      SECRETS block of `docker/env.template`.** Use
      `python -c "import secrets; print(secrets.token_urlsafe(32))"`.
      Generate each independently — `APP_SECRET`, `AUTH_SECRET`, and
      `INTERNAL_SERVICE_JWT_SECRET` are three distinct trust domains.
- [ ] **Configure Docker secrets / external secret manager** for
      production (GCP Secret Manager, AWS Secrets Manager, etc.).
      The prod compose's `SECRETS_PROVIDER` env var routes platform
      ecosystems to the chosen backend.
- [x] **`.env` files are gitignored.** `docker/.env` and
      `docker/.env.*` are in `.gitignore`.
- [ ] **Implement secrets rotation policy** (90 days suggested).
      `AUTH_SECRET` and JWT signing keys are straightforward to
      rotate; `APP_SECRET` rotation requires a coordinated
      re-encryption migration — see
      [`CREDENTIAL_ARCHITECTURE.md`](../architecture/CREDENTIAL_ARCHITECTURE.md#how-to-recipes).

### Database Security
- [ ] **Enable SSL/TLS** for PostgreSQL connections
- [ ] **Create non-superuser database account** with minimal privileges
- [ ] **Use strong database password** (64+ characters)
- [ ] **Enable encrypted backups**
- [ ] **Configure connection pooling limits**

### Authentication
- [ ] **Implement MFA** for all admin accounts
- [ ] **Enforce password complexity** (min 12 chars, mixed case, numbers, symbols)
- [ ] **Set JWT expiration to < 1 hour**
- [ ] **Implement refresh token rotation**
- [ ] **Add account lockout** after 5 failed attempts

---

## 🔒 High Priority - Pre-Launch

### Infrastructure
- [ ] **Configure HTTPS** with valid SSL certificates
- [ ] **Set up auto-renewal** for SSL certificates
- [ ] **Enable HTTP → HTTPS redirect**
- [ ] **Configure security headers** (HSTS, CSP, X-Frame-Options)
- [ ] **Set up WAF** (Web Application Firewall)
- [ ] **Enable DDoS protection**

### Network Security
- [ ] **Isolate database network** (no public access)
- [ ] **Isolate backend network** (no public access)
- [ ] **Configure firewall rules** (whitelist only)
- [ ] **Enable container security** (non-root user, read-only filesystem)
- [ ] **Scan container images** for vulnerabilities

### API Security
- [ ] **Rate limiting on all endpoints**
- [ ] **Input validation and sanitization**
- [ ] **Configure CORS properly** (whitelist specific origins)
- [ ] **Implement request size limits** (10MB max)
- [ ] **Add API versioning**

---

## ⚙️ Medium Priority - Post-Launch

### Monitoring
- [ ] **Set up security event logging**
- [ ] **Configure real-time alerting** (PagerDuty/Slack)
- [ ] **Implement log aggregation** (ELK Stack/Splunk)
- [ ] **Set log retention policy** (90 days minimum)
- [ ] **Create security dashboards**

### Compliance
- [ ] **Publish privacy policy**
- [ ] **Publish terms of service**
- [ ] **Implement GDPR data export**
- [ ] **Implement GDPR data deletion**
- [ ] **Add cookie consent banner**
- [ ] **Document data retention policies**

### Testing
- [ ] **Run penetration testing**
- [ ] **Run vulnerability scanning**
- [ ] **Perform load testing** with security features
- [ ] **Test incident response procedures**
- [ ] **Run security regression tests**

---

## 📋 Ongoing Maintenance

### Daily
- [ ] Monitor security alerts
- [ ] Review failed login attempts
- [ ] Check for unusual API activity
- [ ] Verify backup completion

### Weekly
- [ ] Review security logs
- [ ] Update security rules
- [ ] Check for CVEs in dependencies
- [ ] Review access control

### Monthly
- [ ] Rotate secrets and keys
- [ ] Deploy security patches
- [ ] Review security metrics
- [ ] Run vulnerability scans
- [ ] Audit user access

### Quarterly
- [ ] Comprehensive security audit
- [ ] Penetration testing
- [ ] Security training for team
- [ ] Incident response drill
- [ ] Compliance review

---

## 🔧 Quick Commands

### Generate Secrets
```bash
python scripts/generate_secrets.py
```

### Rotate Secrets
```bash
python scripts/security/rotate_all_secrets.py --environment production
```

### Scan Containers
```bash
trivy image --severity HIGH,CRITICAL laborforge-api:latest
```

### View Security Logs
```bash
docker exec -it api-1 python scripts/security/audit_security_logs.py --since "today"
```

### Revoke All Sessions (Emergency)
```bash
docker exec -it api-1 python scripts/security/revoke_all_sessions.py
```

---

## 📞 Emergency Contacts

**Security Team:** security@laborforge.com  
**Incident Response:** [Configure in incident response plan]  
**On-Call:** [Configure PagerDuty/Opsgenie]

---

## 📚 Additional Resources

- [Full Security Hardening Guide](./PRODUCTION_SECURITY_HARDENING.md)
- [Security Guide](./SECURITY_GUIDE.md)
- [Incident Response Plan](./INCIDENT_RESPONSE_PLAN.md)
- [API Key Hardening](./API_KEY_HARDENING.md)

---

**Last Updated:** 2025-10-29  
**Version:** 1.0
