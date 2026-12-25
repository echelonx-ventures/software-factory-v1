# ============================================================================
# Multi-Region Disaster Recovery -- AI Production OS
# ============================================================================
#
# This module defines the secondary region deployment for disaster recovery.
# It creates:
#   - Read replica in secondary region
#   - Cross-region RDS replication
#   - DNS failover via Route 53
#   - Cross-region S3 replication for backups
#
# Usage: Apply this module with a separate vars file for the secondary region.
#   terraform apply -var-file=vars/us-west-2.tfvars
#
# ============================================================================

terraform {
  required_version = ">= 1.5.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.0"
    }
  }
}

# ---------------------------------------------------------------------------
# Providers
# ---------------------------------------------------------------------------

variable "primary_region" {
  description = "Primary AWS region (where the main infrastructure lives)"
  type        = string
  default     = "us-east-1"
}

variable "secondary_region" {
  description = "Secondary AWS region for disaster recovery"
  type        = string
  default     = "us-west-2"
}

variable "project_name" {
  description = "Project name used for resource naming"
  type        = string
  default     = "ai-production-os"
}

variable "environment" {
  description = "Environment name (e.g. production, staging)"
  type        = string
  default     = "production"
}

variable "backup_bucket_name" {
  description = "S3 bucket name for backups"
  type        = string
  default     = "aios-backups"
}

variable "hosted_zone_id" {
  description = "Route 53 hosted zone ID for DNS failover"
  type        = string
  default     = ""
}

variable "db_instance_class" {
  description = "RDS instance class for the read replica"
  type        = string
  default     = "db.r6g.xlarge"
}

variable "db_subnet_group_name" {
  description = "RDS subnet group name"
  type        = string
  default     = "aios-db-subnet-group"
}

variable "vpc_cidr_secondary" {
  description = "VPC CIDR for the secondary region"
  type        = string
  default     = "10.1.0.0/16"
}

# ---------------------------------------------------------------------------
# Secondary region provider
# ---------------------------------------------------------------------------

provider "aws" {
  region = var.secondary_region

  default_tags {
    tags = {
      Project     = var.project_name
      Environment = var.environment
      ManagedBy   = "terraform"
      Role        = "disaster-recovery"
    }
  }
}

# Primary region provider (for data sources)
data "aws_region" "primary" {
  name = var.primary_region
}

data "aws_region" "secondary" {
  name = var.secondary_region
}

# ---------------------------------------------------------------------------
# VPC for secondary region
# ---------------------------------------------------------------------------

resource "aws_vpc" "secondary" {
  cidr_block           = var.vpc_cidr_secondary
  enable_dns_hostnames = true
  enable_dns_support   = true

  tags = {
    Name = "${var.project_name}-${var.secondary_region}-vpc"
  }
}

resource "aws_subnet" "secondary_public" {
  count             = 2
  vpc_id            = aws_vpc.secondary.id
  cidr_block        = cidrsubnet(var.vpc_cidr_secondary, 8, count.index)
  availability_zone = "${var.secondary_region}${count.index == 0 ? "a" : "b"}"

  map_public_ip_on_launch = true

  tags = {
    Name = "${var.project_name}-${var.secondary_region}-public-${count.index + 1}"
  }
}

resource "aws_internet_gateway" "secondary" {
  vpc_id = aws_vpc.secondary.id

  tags = {
    Name = "${var.project_name}-${var.secondary_region}-igw"
  }
}

resource "aws_route_table" "secondary_public" {
  vpc_id = aws_vpc.secondary.id

  route {
    cidr_block = "0.0.0.0/0"
    gateway_id = aws_internet_gateway.secondary.id
  }

  tags = {
    Name = "${var.project_name}-${var.secondary_region}-public-rt"
  }
}

resource "aws_route_table_association" "secondary_public" {
  count          = 2
  subnet_id      = aws_subnet.secondary_public[count.index].id
  route_table_id = aws_route_table.secondary_public.id
}

# ---------------------------------------------------------------------------
# RDS Read Replica (cross-region)
# ---------------------------------------------------------------------------

resource "aws_db_instance" "replica" {
  identifier          = "${var.project_name}-db-replica-${var.secondary_region}"
  engine              = "postgres"
  engine_version      = "16"
  instance_class      = var.db_instance_class

  # Cross-region replication -- this creates a read replica from the primary
  replicate_source_db = "arn:aws:rds:${var.primary_region}:" \
                        ":db:${var.project_name}-db-primary"

  db_subnet_group_name   = var.db_subnet_group_name
  vpc_security_group_ids = [aws_security_group.rds.id]
  multi_az               = true

  # Storage
  storage_type       = "gp3"
  allocated_storage  = 100
  max_allocated_storage = 1000
  storage_encrypted  = true

  # Backup (replicas inherit backup settings but we override for DR)
  backup_retention_period = 7
  backup_window           = "03:00-04:00"

  # Security
  publicly_accessible = false
  iam_database_auth_enabled = true

  # Maintenance
  maintenance_window = "sun:04:00-sun:05:00"

  # Allow promotion to standalone (for failover)
  copy_tags_to_snapshot = true

  tags = {
    Name = "${var.project_name}-db-replica-${var.secondary_region}"
    Role = "read-replica"
  }
}

# ---------------------------------------------------------------------------
# Security Groups
# ---------------------------------------------------------------------------

resource "aws_security_group" "rds" {
  name_prefix = "${var.project_name}-rds-dr-"
  description = "Allow PostgreSQL access to read replica"
  vpc_id      = aws_vpc.secondary.id

  ingress {
    description = "PostgreSQL from primary region VPC"
    from_port   = 5432
    to_port     = 5432
    protocol    = "tcp"
    cidr_blocks = ["10.0.0.0/8"]  # Internal VPCs
  }

  egress {
    description = "Allow all outbound"
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }

  tags = {
    Name = "${var.project_name}-rds-dr-sg"
  }
}

resource "aws_security_group" "app" {
  name_prefix = "${var.project_name}-app-dr-"
  description = "Allow application traffic in DR region"
  vpc_id      = aws_vpc.secondary.id

  ingress {
    description = "HTTPS"
    from_port   = 443
    to_port     = 443
    protocol    = "tcp"
    cidr_blocks = ["0.0.0.0/0"]
  }

  ingress {
    description = "HTTP (internal)"
    from_port   = 8000
    to_port     = 8000
    protocol    = "tcp"
    cidr_blocks = [var.vpc_cidr_secondary]
  }

  egress {
    description = "Allow all outbound"
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }

  tags = {
    Name = "${var.project_name}-app-dr-sg"
  }
}

# ---------------------------------------------------------------------------
# Route 53 Health Checks and Failover Routing
# ---------------------------------------------------------------------------

resource "aws_route53_health_check" "primary" {
  count = var.hosted_zone_id != "" ? 1 : 0

  type                = "HTTP"
  fqdn                = "${var.project_name}.${var.environment}.example.com"
  port                = 443
  resource_path       = "/health"
  failure_threshold   = 3
  request_interval    = "30"

  tags = {
    Name = "${var.project_name}-primary-health"
    Role = "failover-primary"
  }
}

resource "aws_route53_health_check" "secondary" {
  count = var.hosted_zone_id != "" ? 1 : 0

  type                = "HTTP"
  fqdn                = "dr-${var.project_name}.${var.environment}.example.com"
  port                = 443
  resource_path       = "/health"
  failure_threshold   = 3
  request_interval    = "30"

  tags = {
    Name = "${var.project_name}-secondary-health"
    Role = "failover-secondary"
  }
}

resource "aws_route53_record" "primary_failover" {
  count = var.hosted_zone_id != "" ? 1 : 0

  zone_id = var.hosted_zone_id
  name    = "${var.project_name}.${var.environment}.example.com"
  type    = "A"

  failover_routing_policy {
    type = "PRIMARY"
  }

  set_identifier  = "primary"
  health_check_id = var.hosted_zone_id != "" ? aws_route53_health_check.primary[0].id : null

  alias {
    name                   = "primary-alb.${var.primary_region}.elb.amazonaws.com"
    zone_id                = data.aws_elb_hosted_zone_id.primary.id
    evaluate_target_health = true
  }
}

resource "aws_route53_record" "secondary_failover" {
  count = var.hosted_zone_id != "" ? 1 : 0

  zone_id = var.hosted_zone_id
  name    = "${var.project_name}.${var.environment}.example.com"
  type    = "A"

  failover_routing_policy {
    type = "SECONDARY"
  }

  set_identifier = "secondary-dr"

  alias {
    name                   = "dr-alb.${var.secondary_region}.elb.amazonaws.com"
    zone_id                = data.aws_elb_hosted_zone_id.secondary.id
    evaluate_target_health = false
  }
}

data "aws_elb_hosted_zone_id" "primary" {
  region = var.primary_region
}

data "aws_elb_hosted_zone_id" "secondary" {
  region = var.secondary_region
}

# DR subdomain for direct access to secondary region
resource "aws_route53_record" "dr_alias" {
  count = var.hosted_zone_id != "" ? 1 : 0

  zone_id = var.hosted_zone_id
  name    = "dr-${var.project_name}.${var.environment}.example.com"
  type    = "A"

  alias {
    name                   = "dr-alb.${var.secondary_region}.elb.amazonaws.com"
    zone_id                = data.aws_elb_hosted_zone_id.secondary.id
    evaluate_target_health = false
  }
}

# ---------------------------------------------------------------------------
# Cross-Region S3 Replication for Backups
# ---------------------------------------------------------------------------

# Note: The primary bucket should be created in the primary region module.
# Here we create the destination bucket and replication configuration.

resource "aws_s3_bucket" "backup_replica" {
  provider = aws.secondary

  bucket = "${var.backup_bucket_name}-${var.secondary_region}"

  tags = {
    Name = "${var.backup_bucket_name}-${var.secondary_region}"
    Role = "backup-replica"
  }
}

resource "aws_s3_bucket_versioning" "backup_replica" {
  provider = aws.secondary

  bucket = aws_s3_bucket.backup_replica.id

  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "backup_replica" {
  provider = aws.secondary

  bucket = aws_s3_bucket.backup_replica.id

  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm     = "aws:kms"
      kms_master_key_id = aws_kms_key.backup_replica.arn
    }
    bucket_key_enabled = true
  }
}

resource "aws_s3_bucket_public_access_block" "backup_replica" {
  provider = aws.secondary

  bucket = aws_s3_bucket.backup_replica.id

  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

# KMS key for secondary region backup encryption
resource "aws_kms_key" "backup_replica" {
  description             = "KMS key for backup replication in ${var.secondary_region}"
  deletion_window_in_days = 30
  enable_key_rotation     = true

  tags = {
    Name = "${var.project_name}-backup-kms-${var.secondary_region}"
  }
}

resource "aws_kms_alias" "backup_replica" {
  name          = "alias/${var.project_name}-backup-${var.secondary_region}"
  target_key_id = aws_kms_key.backup_replica.key_id
}

# Lifecycle rules for secondary backups
resource "aws_s3_bucket_lifecycle_configuration" "backup_replica" {
  provider = aws.secondary

  bucket = aws_s3_bucket.backup_replica.id

  rule {
    id     = "transition-to-ia"
    status = "Enabled"

    filter {
      prefix = "backups/"
    }

    transition {
      days          = 7
      storage_class = "STANDARD_IA"
    }

    transition {
      days          = 30
      storage_class = "GLACIER"
    }

    transition {
      days          = 365
      storage_class = "DEEP_ARCHIVE"
    }
  }

  rule {
    id     = "expire-old-backups"
    status = "Enabled"

    filter {
      prefix = "backups/"
    }

    expiration {
      days = 90  # Keep 90 days in secondary (longer than primary)
    }
  }
}

# ---------------------------------------------------------------------------
# Outputs
# ---------------------------------------------------------------------------

output "replica_db_endpoint" {
  description = "Read replica database endpoint in secondary region"
  value       = aws_db_instance.replica.endpoint
}

output "replica_db_arn" {
  description = "ARN of the read replica"
  value       = aws_db_instance.replica.arn
}

output "backup_replica_bucket" {
  description = "S3 bucket for replicated backups in secondary region"
  value       = aws_s3_bucket.backup_replica.id
}

output "secondary_vpc_id" {
  description = "VPC ID in the secondary region"
  value       = aws_vpc.secondary.id
}

output "secondary_subnet_ids" {
  description = "Public subnet IDs in the secondary region"
  value       = aws_subnet.secondary_public[*].id
}

output "failover_dns_primary" {
  description = "Route 53 primary failover record"
  value       = var.hosted_zone_id != "" ? aws_route53_record.primary_failover[0].fqdn : null
}

output "failover_dns_secondary" {
  description = "Route 53 secondary failover record (DR subdomain)"
  value       = var.hosted_zone_id != "" ? aws_route53_record.dr_alias[0].fqdn : null
}
