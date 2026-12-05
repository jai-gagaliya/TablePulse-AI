# TablePulse AI — Controlled Restaurant Pilot Security Runbook

> **Scope:** Security operations, secret management, HTTPS reverse proxy, encrypted SQLite backup/recovery, and isolated camera networking for a **single-restaurant controlled LAN/HTTPS pilot**. TablePulse AI is not yet hardened for internet-facing multi-tenant SaaS deployment (see Phase 6 audit blockers).

---

## 1. Production Secret Generation & Rotation

In `APP_ENV=production`, startup **fails closed** (`RuntimeError`) if any required key is missing, placeholder-like, weak, shared across keys, or if `CORS_ORIGINS` / `TRUSTED_PROXY_IPS` includes `*`. `data/.runtime_keys` is ignored in production.

### Generate 4 Independent Secrets (never store in Git)

```bash
python3 - <<'PY'
import secrets
from cryptography.fernet import Fernet

print("JWT_SECRET_KEY=" + secrets.token_urlsafe(48))
print("CREDENTIAL_ENCRYPTION_KEY=" + Fernet.generate_key().decode())
print("CV_INGEST_TOKEN=" + secrets.token_urlsafe(32))
print("BACKUP_ENCRYPTION_KEY=" + Fernet.generate_key().decode())
PY
```

Store generated values in `.env` with `chmod 600 .env`. Verify Git ignores `.env`, `data/`, `backups/`, `*.db*`, `*.tpbak`, `*.pem`, and `*.key`.

### Rotation Procedures
- **`JWT_SECRET_KEY`**: Replace in `.env` and restart backend. All existing staff sessions are immediately invalidated and staff must sign in again.
- **`CV_INGEST_TOKEN`**: Replace in `.env` and restart both backend and external CV workers simultaneously.
- **`CREDENTIAL_ENCRYPTION_KEY`** (encrypts camera RTSP credentials in DB): Because camera rows in SQLite store Fernet ciphertexts encrypted under the previous key, re-encrypt stored camera URLs (`CredentialVault.decrypt()` with `OLD_KEY` -> `CredentialVault.encrypt()` with `NEW_KEY`) inside a maintenance window before switching `CREDENTIAL_ENCRYPTION_KEY` and restarting.
- **`BACKUP_ENCRYPTION_KEY`**: Keep old backup keys in your offline password manager / vault as long as archived `.tpbak` files created under that key are retained. New backups automatically use the current `BACKUP_ENCRYPTION_KEY`.

---

## 2. HTTPS Reverse Proxy & Trusted Forwarded Headers

Run FastAPI Uvicorn bound cleanly to loopback (or include `--forwarded-allow-ips=<TRUSTED_PROXY_IPS>` matching your `.env` `TRUSTED_PROXY_IPS` if behind a proxy on another LAN host):
`--host 127.0.0.1 --port 8000 --workers 1 --proxy-headers --forwarded-allow-ips=127.0.0.1`.

- Set `TRUSTED_PROXY_IPS=127.0.0.1,::1` (or your dedicated reverse-proxy LAN IP if proxy runs on another host) in `.env`.
- `ProxyHeadersMiddleware` restricts `X-Forwarded-For` and `X-Forwarded-Proto` trust exclusively to `TRUSTED_PROXY_IPS` so untrusted clients cannot spoof IP headers to bypass login rate limits.
- Set explicit HTTPS origins in `.env`, e.g. `CORS_ORIGINS=https://tablepulse.example.local`.
- Reference configs:
  - Nginx: `deploy/nginx/tablepulse.conf`
  - Caddy v2: `deploy/caddy/Caddyfile`

### TLS Certificate Renewal
- **Public DNS / Let's Encrypt (Nginx + Certbot)**:
  ```bash
  sudo certbot --nginx -d tablepulse.example.local
  sudo certbot renew --dry-run
  # Systemd timer or cron (`0 3 * * * certbot renew --quiet --deploy-hook "systemctl reload nginx"`)
  ```
- **Private LAN Hostname (Caddy `tls internal`)**:
  Caddy automatically rotates short-lived internal leaf certificates; install Caddy's root certificate (`/var/lib/caddy/.local/share/caddy/pki/authorities/local/root.crt`) on authorized pilot tablets/terminals.

---

## 3. SQLite Database Permissions, Encrypted Backup & Recovery

### File Permissions
SQLite database files (`data/tablepulse.db`, `-wal`, `-shm`) and encrypted backups must remain `0600` (`-rw-------`, accessible only to the service user):

```bash
chmod 600 data/tablepulse.db*
```

`SQLiteStorage` enforces `0o600` on main, `-wal`, and `-shm` files on connection open and schema initialization.

### Creating an Encrypted Backup
Requires `BACKUP_ENCRYPTION_KEY` in `.env` or passed via environment:

```bash
.venv/bin/python scripts/backup_restore.py backup \
  --db ./data/tablepulse.db \
  --out-dir ./backups
```

This uses SQLite's online `Connection.backup()` API (WAL-safe consistency), gzips the snapshot, encrypts it with Fernet (`BACKUP_ENCRYPTION_KEY`), writes a `0600` `.tpbak` archive, and verifies SHA-256 integrity.

### Testing Recovery Safely (Never Overwrite Live DB Directly)
Always restore into a temporary path first and inspect consistency before swapping during downtime:

```bash
.venv/bin/python scripts/backup_restore.py restore \
  --backup ./backups/tablepulse_backup_YYYYMMDDTHHMMSSZ.tpbak \
  --dest /tmp/tablepulse_verify.db

.venv/bin/python scripts/backup_restore.py verify \
  --db /tmp/tablepulse_verify.db
```

For production cutover after verification:
1. Stop TablePulse backend service cleanly (`systemctl stop tablepulse`).
2. Move old `data/tablepulse.db*` aside to a safety copy.
3. Restore `.tpbak` to `data/tablepulse.db` (`chmod 600`).
4. Start backend and confirm `/api/health` and login work.

---

## 4. Camera & CV Network Security (Controlled Pilot Requirements)

1. **Dedicated Camera VLAN**: Place IP/CCTV cameras on an isolated VLAN (`VLAN_CCTV`) with **no default gateway to the internet** and **no access to corporate/POS/guest Wi-Fi subnets**.
2. **Explicit Firewall Allowlist**: Allow only `TCP/554` (RTSP) and `TCP/443`/`554` (RTSPS) **from the TablePulse CV host IP -> Camera IPs**. Block camera-initiated outbound connections (`ESTABLISHED,RELATED` only back to CV host).
3. **Isolate CV Host**: Run FastAPI/CV worker in a segmented host/container without access to cloud metadata (`169.254.169.254`, blocked at both app URL validation and host firewall) or unrelated internal admin services.
4. **Credential Hygiene**: Configure dedicated non-admin read-only RTSP viewing accounts per camera with strong passwords; TablePulse encrypts stored `stream_url` credentials at rest with `CREDENTIAL_ENCRYPTION_KEY` (`CredentialVault`) and masks passwords in API responses.
5. **Application-Layer SSRF Enforcement**: `backend/app/services/camera_security.py` blocks cloud metadata IPs/hostnames, link-local/multicast/unspecified IPs, `file://`/`gopher://`/`ftp://`, path traversal (`..`), non-video local extensions, loopback targets in production, and private-IP `http://`/`https://` targets in production — while permitting authenticated LAN `rtsp://` / `rtsps://` camera streams.

---

## 5. Python Runtime & Dependency Security Policy

- **Pilot Host Runtime Requirement (`Python >= 3.11`)**: Python 3.9 reached End-of-Life in October 2025. Many security-patched 2026 releases of core dependencies (`starlette`, `python-multipart`, `anyio`, `pillow`, `urllib3`, `requests`, `torch`, `filelock`, `fsspec`, `msgpack`, `pip`) require `Python >= 3.10`/`>= 3.11`. Always provision pilot servers with **Python 3.11+** before installing `backend/requirements.txt` and `cv_engine/requirements.txt`.
- **Vulnerability Scanning in CI / Pre-Deploy**:
  ```bash
  .venv/bin/pip-audit
  (cd frontend && npm audit --omit=dev)
  ```
- Keep YOLOv8 `.pt` model checkpoints read-only in a trusted local directory (`data/models/`) and never load untrusted third-party pickle/PyTorch `.pt` files (`torch` `PYSEC-2026-139` / unsafe deserialization exposure).

