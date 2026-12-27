# Disaster Recovery Runbook

> **Outdated.** This describes an earlier design and scripts that the Docker setup does not use.
> For the backups that really run, and how to restore them, see "Backups" in the [README](../README.md).

> **AI Production OS** -- Actionable procedures for disaster recovery scenarios.
>
> - **RTO (Recovery Time Objective):** 1 hour
> - **RPO (Recovery Point Objective):** 4 hours (last incremental backup)
>
> Last reviewed: 2026-04-28 | Owner: Platform Engineering

---

## Table of Contents

1. [Quick Reference](#quick-reference)
2. [Disaster Scenarios](#disaster-scenarios)
   - [Database Failure](#1-database-failure)
   - [Region Failure](#2-region-failure)
   - [Data Corruption](#3-data-corruption)
   - [Security Incident](#4-security-incident)
   - [Full Service Outage](#5-full-service-outage)
3. [Recovery Procedures](#recovery-procedures)
4. [Escalation Contacts](#escalation-contacts)
5. [Communication Templates](#communication-templates)
6. [Post-Incident Review](#post-incident-review)
7. [Recovery Testing Schedule](#recovery-testing-schedule)

---

## Quick Reference

| Scenario | RTO | RPO | Primary Tool | Command |
|---|---|---|---|---|
| Database failure | 30 min | 4 hrs | `restore_db.py` | See [DB Recovery](#1-database-failure) |
| Region failure | 1 hr | 4 hrs | Route 53 + multi-region | See [Region Failover](#2-region-failure) |
| Data corruption | 15 min | 1 min | `pitr.py` | See [PITR](#3-data-corruption) |
| Security incident | 1 hr | 4 hrs | Isolate + restore | See [Security](#4-security-incident) |
| Full outage | 1 hr | 4 hrs | All tools | See [Full Outage](#5-full-service-outage) |

### Environment Variables Required for Recovery

```bash
export DB_HOST=<database-host>
export DB_PORT=5432
export DB_NAME=ai_os
export DB_USER=postgres
export DB_PASSWORD=<password>
export BACKUP_ENCRYPTION_KEY=<64-char-hex-key>
export AWS_DEFAULT_REGION=us-east-1
```

### Recovery Scripts

| Script | Purpose |
|---|---|
| `scripts/backup_db.py` | Create/rotate backups |
| `scripts/restore_db.py` | Full restore from backup |
| `scripts/pitr.py` | Point-in-time recovery |
| `core/state_manager.py` | Application state backup/restore |

---

## Disaster Scenarios

### 1. Database Failure

**Symptoms:**
- Health check returns unhealthy
- Application errors connecting to PostgreSQL
- pg_is_in_recovery() returns true unexpectedly

**Detection:** Automated via health check monitoring + PagerDuty alerts.

**Response Steps:**

1. **Assess the failure** (5 min)
   ```bash
   # Check database connectivity
   psql -h $DB_HOST -p $DB_PORT -U $DB_USER -d $DB_NAME -c "SELECT 1"

   # Check if PostgreSQL is running
   pg_isready -h $DB_HOST -p $DB_PORT

   # Check PostgreSQL logs
   kubectl logs -l app=postgresql --tail=100
   ```

2. **Determine if this is a failover scenario** (5 min)
   ```bash
   # Check if a read replica exists and is available
   psql -h $DB_REPLICA_HOST -p $DB_PORT -U $DB_USER -d $DB_NAME -c "SELECT pg_is_in_recovery()"
   ```

3. **Restore from backup** (15-30 min)
   ```bash
   # List available backups
   aws s3 ls s3://aios-backups/backups/ --recursive | sort

   # Restore the latest full backup
   python scripts/restore_db.py \
     --uri s3://aios-backups/backups/backup_default_full_YYYYMMDDT020000Z.sql.gz.enc \
     --force

   # Verify the restore
   # The script automatically runs post-restore verification
   ```

4. **Recover application state** (5 min)
   ```bash
   # Restore Redis state if available
   python core/state_manager.py restore \
     --input /tmp/aios_state_YYYYMMDDT*.json
   ```

5. **Verify and resume** (5 min)
   ```bash
   # Check health endpoint
   curl -s http://localhost:8000/health | jq .

   # Verify critical tables
   psql -h $DB_HOST -p $DB_PORT -U $DB_USER -d $DB_NAME \
     -c "SELECT 'projects', COUNT(*) FROM projects UNION ALL
         SELECT 'users', COUNT(*) FROM users"
   ```

---

### 2. Region Failure

**Symptoms:**
- All services in primary region unreachable
- Route 53 health checks failing
- CloudWatch/monitoring showing region-wide outage

**Detection:** Automated via Route 53 health checks and multi-region monitoring.

**Response Steps:**

1. **Confirm region failure** (5 min)
   ```bash
   # Check primary region status
   aws ec2 describe-instance-status --region us-east-1

   # Check secondary region
   aws ec2 describe-instance-status --region us-west-2
   ```

2. **Trigger failover** (10 min)
   - Route 53 automatically routes to secondary region via failover routing policy
   - If automatic failover doesn't trigger, manually update DNS:
     ```bash
     aws route53 change-resource-record-sets \
       --hosted-zone-id $HOSTED_ZONE_ID \
       --change-batch file://failover-manual.json
     ```

3. **Promote read replica** (15 min)
   ```bash
   # In the secondary region
   aws rds promote-read-replica \
     --db-instance-identifier aios-db-replica-us-west-2

   # Wait for promotion to complete
   aws rds wait db-instance-available \
     --db-instance-identifier aios-db-replica-us-west-2
   ```

4. **Update application configuration** (5 min)
   - Update DB_HOST environment variable to point to secondary region database
   - Restart application servers in secondary region

5. **Verify services** (10 min)
   - Check all health endpoints in secondary region
   - Verify data consistency with primary (if accessible)

---

### 3. Data Corruption

**Symptoms:**
- Unexpected data values or missing records
- Constraint violations on normal operations
- Reports showing incorrect aggregations

**Detection:** Data integrity monitoring + application error alerts.

**Response Steps:**

1. **Identify corruption scope** (5 min)
   ```bash
   # Check which tables are affected
   psql -h $DB_HOST -d $DB_NAME -c "
     SELECT schemaname, tablename, n_live_tup, n_dead_tup
     FROM pg_stat_user_tables
     ORDER BY n_live_tup DESC
   "

   # Check for constraint violations
   psql -h $DB_HOST -d $DB_NAME -c "
     SELECT conname, conrelid::regclass
     FROM pg_constraint
     WHERE contype = 'c'
   "
   ```

2. **Perform Point-in-Time Recovery** (15-30 min)
   ```bash
   # PITR to just before the corruption occurred
   python scripts/pitr.py restore \
     --backup-source s3://aios-backups/backups/backup_default_full_YYYYMMDDT020000Z.sql.gz.enc \
     --time "2026-04-28T01:00:00Z"

   # Or recover to a specific transaction
   python scripts/pitr.py restore \
     --backup-source s3://aios-backups/backups/backup_default_full_YYYYMMDDT020000Z.sql.gz.enc \
     --xid 12345678
   ```

3. **Verify recovered data** (10 min)
   ```bash
   # Run post-restore verification
   python scripts/restore_db.py --file <backup> --verify

   # Compare row counts with known-good values
   # Compare critical data snapshots
   ```

4. **Recover application state** (5 min)
   - Restore Redis state from closest snapshot before corruption

---

### 4. Security Incident

**Symptoms:**
- Unauthorized access detected
- Data exfiltration suspected
- Compromised credentials or accounts

**Detection:** Security monitoring (GuardDuty, CloudTrail, WAF logs).

**Response Steps:**

1. **Isolate affected systems** (5 min)
   ```bash
   # Block suspicious IPs at WAF
   aws wafv2 update-ip-set \
     --name blocked-ips \
     --scope REGIONAL \
     --id $IP_SET_ID \
     --addresses <suspicious-ips>

   # Revoke compromised credentials
   aws iam deactivate-mfa-device --user-name <user> --serial-number <serial>
   aws iam create-access-key --user-name <user>  # Rotate keys
   ```

2. **Preserve evidence** (10 min)
   ```bash
   # Create forensic backup before any changes
   python scripts/backup_db.py --type full --org-id forensics

   # Snapshot current state
   python core/state_manager.py snapshot --output /tmp/forensics_state.json

   # Preserve CloudTrail logs
   aws s3 sync s3://aios-cloudtrail-logs/ ./forensics/cloudtrail/
   ```

3. **Assess impact** (15 min)
   - Review audit logs for unauthorized changes
   - Check data access patterns in CloudTrail
   - Identify compromised resources

4. **Restore from clean backup** (30 min)
   ```bash
   # Find the last known clean backup (before incident)
   aws s3 ls s3://aios-backups/backups/ | grep "<incident-start-time>"

   # Restore from clean backup
   python scripts/restore_db.py \
     --uri s3://aios-backups/backups/backup_default_full_<clean-timestamp>.sql.gz.enc \
     --force

   # Restore application state
   python core/state_manager.py restore \
     --input /tmp/aios_state_<clean-timestamp>.json
   ```

5. **Rotate all secrets** (10 min)
   - Database credentials
   - API keys
   - JWT signing keys
   - Encryption keys
   - Redis passwords

---

### 5. Full Service Outage

**Symptoms:**
- All API endpoints returning 5xx errors
- No response from application servers
- Database and Redis unreachable

**Response Steps:**

1. **Declare incident** (immediate)
   - Create incident channel in Slack (#incident-response)
   - Page on-call engineer
   - Start incident timer

2. **Assess scope** (5 min)
   ```bash
   # Check all infrastructure components
   kubectl get pods --all-namespaces
   aws rds describe-db-instances --region us-east-1
   aws elasticache describe-cache-clusters --region us-east-1
   ```

3. **Prioritize recovery order:**
   1. Database (PostgreSQL)
   2. Cache (Redis)
   3. Application servers
   4. Load balancer / DNS

4. **Database recovery** (15 min)
   ```bash
   # If RDS instance is unresponsive, try reboot
   aws rds reboot-db-instance --db-instance-identifier aios-db-primary

   # If reboot fails, restore from latest backup
   python scripts/restore_db.py \
     --uri s3://aios-backups/backups/backup_default_full_latest.sql.gz.enc
   ```

5. **Application recovery** (15 min)
   ```bash
   # Restart application pods
   kubectl rollout restart deployment/aios-api

   # Verify health
   curl -s http://localhost:8000/health | jq .
   ```

6. **State recovery** (5 min)
   ```bash
   # Restore Redis state
   python core/state_manager.py restore \
     --input /tmp/latest_state_snapshot.json
   ```

7. **Verify end-to-end** (10 min)
   - Run smoke tests
   - Check critical user flows
   - Monitor error rates for 15 minutes

---

## Recovery Procedures

### Backup Verification Procedure

Run this weekly to ensure backups are restorable:

```bash
# 1. Create a test backup and verify
python scripts/backup_db.py --type full --verify

# 2. Run PITR recovery test
python scripts/pitr.py test-recovery

# 3. Verify application state backup
python core/state_manager.py snapshot --output /tmp/verify_state.json
python core/state_manager.py restore --input /tmp/verify_state.json
```

### Backup Rotation Check

```bash
# Verify old backups are being cleaned up
python scripts/backup_db.py --rotate --rotate-type full
python scripts/backup_db.py --rotate --rotate-type incremental
python scripts/backup_db.py --rotate --rotate-type schema
```

### S3 Lifecycle Verification

```bash
# Check lifecycle rules are applied
aws s3api get-bucket-lifecycle-configuration --bucket aios-backups

# Verify cross-region replication
aws s3api get-bucket-replication --bucket aios-backups
```

---

## Escalation Contacts

| Role | Name | Contact | Response Time |
|---|---|---|---|
| On-Call Engineer | [Rotating] | PagerDuty | 15 min |
| Platform Lead | [Name] | Slack @platform-lead | 30 min |
| Engineering Manager | [Name] | Phone / Slack | 1 hr |
| VP Engineering | [Name] | Phone | 2 hr |
| CTO | [Name] | Phone | 4 hr |

### External Contacts

| Service | Contact | Reference |
|---|---|---|
| AWS Support | AWS Console (Premium Support) | Case ID tracking |
| Database Vendor | [If using managed DB] | Support ticket |
| Security Team | security@company.com | security-incident@ |

---

## Communication Templates

### Initial Incident Notification

```
Subject: [INCIDENT] AI Production OS - [Severity] - [Brief Description]

Status: Investigating
Severity: P[1-4]
Started: [timestamp UTC]
Incident Commander: [name]

Summary:
[1-2 sentence description of what is happening]

Impact:
- [What users are affected]
- [What functionality is degraded]

Next update: [time] UTC
```

### Recovery In Progress

```
Subject: [UPDATE] AI Production OS - Recovery in progress

Status: Identifying / Recovering
Severity: P[1-4]
Elapsed: [X] minutes

Recovery Actions:
- [Action 1]
- [Action 2]

Estimated completion: [time] UTC
Next update: [time] UTC
```

### Service Restored

```
Subject: [RESOLVED] AI Production OS - Service restored

Status: Resolved
Severity: P[1-4]
Total duration: [X] minutes
Data loss: [None / X records / X minutes]

Recovery Summary:
[What was done to restore service]

Verification:
- [Health check passed]
- [Smoke tests passed]

Post-incident review scheduled: [date/time]
```

---

## Post-Incident Review Process

1. **Schedule review within 48 hours** of incident resolution
2. **Required attendees:** On-call engineer, Platform Lead, Engineering Manager
3. **Review agenda:**
   - Timeline of events
   - Root cause analysis (5 Whys)
   - What went well
   - What could be improved
   - Action items with owners and deadlines
4. **Document in:** Incident retrospective document
5. **Update this runbook** based on lessons learned

### Action Item Tracking

| # | Action | Owner | Due Date | Status |
|---|---|---|---|---|
| 1 | | | | |
| 2 | | | | |

---

## Recovery Testing Schedule

| Test | Frequency | Responsible | Next Due |
|---|---|---|---|
| Backup integrity verification | Daily (automated) | System | - |
| Full restore test (non-prod) | Weekly (automated) | System | - |
| PITR test | Monthly | Platform team | - |
| Full DR failover test | Quarterly | Platform team | - |
| Security incident tabletop | Semi-annually | Security team | - |

### Automated Tests

The following tests run automatically:

- **Daily at 3 AM UTC:** Backup integrity check (`backup_db.py --verify`)
- **Weekly Sunday 4 AM UTC:** Full restore to test database (`restore_db.py --verify`)
- **Monthly first Sunday:** PITR recovery test (`pitr.py test-recovery`)

---

## Appendix A: Backup Locations

| Type | S3 Path | Retention |
|---|---|---|
| Full backups | `s3://aios-backups/backups/backup_*_full_*` | 30 days |
| Incremental (WAL) | `s3://aios-backups/backups/wal/` | 7 days |
| Schema backups | `s3://aios-backups/backups/backup_*_schema_*` | 24 hours |
| State snapshots | `s3://aios-backups/states/` | 7 days |

## Appendix B: Recovery Checklist

Use this checklist during an actual recovery:

- [ ] Incident declared and IC assigned
- [ ] Incident channel created
- [ ] Assessment of scope completed
- [ ] Root cause identified (if applicable)
- [ ] Recovery method selected (full restore / PITR / failover)
- [ ] Pre-restore safety backup created
- [ ] Backup integrity verified
- [ ] Recovery executed
- [ ] Post-restore verification completed
- [ ] Application state restored
- [ ] Health checks passing
- [ ] Smoke tests passing
- [ ] Users notified of recovery
- [ ] Post-incident review scheduled

---

_Fixed: 2026-04-28_
_Document Owner: Platform Engineering_
