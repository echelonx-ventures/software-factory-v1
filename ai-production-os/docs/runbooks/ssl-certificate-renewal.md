# Runbook: SSL Certificate Renewal

> **Purpose:** Procedure for renewing SSL/TLS certificates.
>
> **Last Updated:** 2026-04-28
> **Note:** SSL termination is planned (not yet implemented). This runbook prepares for future deployment.

---

## 1. Current State

SSL/TLS termination is not yet implemented in the Docker Compose stack. The API and frontend serve traffic on unencrypted HTTP (ports 8000 and 3000). SSL setup is part of the production deployment roadmap.

**Planned SSL Architecture:**

```
Internet -> [Nginx/Traefik (TLS)] -> [API :8000] [Frontend :3000]
```

---

## 2. Certificate Management (Planned)

### 2.1 Certificate Types

| Type | Provider | Validity | Auto-Renewal |
|------|----------|----------|-------------|
| Let's Encrypt | Let's Encrypt | 90 days | Yes (certbot) |
| Commercial | DigiCert, Sectigo | 1 year | Manual |
| Self-Signed | Internal CA | 1 year | Manual |

### 2.2 Recommended: Let's Encrypt with certbot

```bash
# Install certbot
apt install certbot

# Obtain certificate
certbot certonly --standalone -d api.yourdomain.com -d app.yourdomain.com

# Certificate location
ls -la /etc/letsencrypt/live/yourdomain.com/
```

---

## 3. Renewal Procedure

### 3.1 Automatic Renewal (certbot)

```bash
# certbot installs a systemd timer or cron job automatically
# Verify it exists
systemctl list-timers | grep certbot

# Or check cron
crontab -l | grep certbot

# Test renewal (dry run)
certbot renew --dry-run

# Force renewal
certbot renew --force-renewal
```

### 3.2 Manual Renewal

```bash
# Stop the TLS terminator (nginx/traefik)
docker compose stop proxy

# Renew certificate
certbot renew

# Restart the TLS terminator
docker compose start proxy

# Verify new certificate
echo | openssl s_client -connect api.yourdomain.com:443 2>/dev/null | openssl x509 -noout -dates
```

### 3.3 Renewal Hook (Restart Services)

Create `/etc/letsencrypt/renewal-hooks/deploy/restart-proxy.sh`:

```bash
#!/bin/bash
# Restart proxy to pick up new certificates
cd /path/to/ai-production-os
docker compose restart proxy
```

```bash
chmod +x /etc/letsencrypt/renewal-hooks/deploy/restart-proxy.sh
```

---

## 4. Verification

### 4.1 Check Certificate Expiry

```bash
# Check local certificate
openssl x509 -in /etc/letsencrypt/live/yourdomain.com/cert.pem -noout -dates

# Check remote certificate
echo | openssl s_client -connect api.yourdomain.com:443 2>/dev/null | openssl x509 -noout -dates

# Check using curl
curl -vI https://api.yourdomain.com 2>&1 | grep -i "expire\|ssl"
```

### 4.2 Certificate Monitoring

```bash
# Add to monitoring (Prometheus blackbox exporter)
# Check certificate expiry via HTTPS probe
curl -s http://localhost:9115/probe?target=https://api.yourdomain.com:443 | grep ssl
```

### 4.3 Alert Before Expiry

Set up alerts to trigger 30 days before expiry:

```bash
# Check days until expiry
openssl x509 -in /etc/letsencrypt/live/yourdomain.com/cert.pem -noout -enddate | \
  awk -F= '{print $2}' | xargs -I{} date -d {} +%s | \
  xargs -I{} echo $(( ({} - $(date +%s)) / 86400 ))
```

---

## 5. Nginx TLS Configuration (Planned)

Create `ai-production-os/infra/nginx.conf`:

```nginx
server {
    listen 443 ssl http2;
    server_name api.yourdomain.com app.yourdomain.com;

    ssl_certificate /etc/letsencrypt/live/yourdomain.com/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/yourdomain.com/privkey.pem;
    ssl_protocols TLSv1.2 TLSv1.3;
    ssl_ciphers ECDHE-ECDSA-AES128-GCM-SHA256:ECDHE-RSA-AES128-GCM-SHA256;
    ssl_prefer_server_ciphers off;

    # API
    location / {
        proxy_pass http://api:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}

# Redirect HTTP to HTTPS
server {
    listen 80;
    server_name api.yourdomain.com app.yourdomain.com;
    return 301 https://$host$request_uri;
}
```

Add to `docker-compose.prod.yml`:

```yaml
  proxy:
    image: nginx:alpine
    ports:
      - "80:80"
      - "443:443"
    volumes:
      - ./infra/nginx.conf:/etc/nginx/conf.d/default.conf:ro
      - /etc/letsencrypt:/etc/letsencrypt:ro
    depends_on:
      - api
      - frontend
```

---

## 6. Emergency: Certificate Expired

```bash
# If certificate has expired and renewal fails:

# 1. Force immediate renewal
certbot renew --force-renewal

# 2. If rate-limited, wait and retry
# Let's Encrypt limits: 5 renewals per week per domain

# 3. If DNS issues, verify DNS resolution
dig api.yourdomain.com

# 4. If port 80 blocked, use DNS challenge
certbot certonly --dns-cloudflare -d api.yourdomain.com

# 5. Temporary: use self-signed certificate
openssl req -x509 -newkey rsa:4096 -keyout key.pem -out cert.pem -days 7 -nodes
# Use with nginx until Let's Encrypt renewal succeeds
```
