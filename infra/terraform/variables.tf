variable "aws_region" {
  description = "AWS region in which to create the network, storage, and database."
  type        = string
}

variable "name_prefix" {
  description = "Lowercase resource-name prefix. Keep it unique within the account and region."
  type        = string
  default     = "bidpilot-prod"

  validation {
    condition     = length(var.name_prefix) >= 3 && length(var.name_prefix) <= 40 && can(regex("^[a-z][a-z0-9-]*[a-z0-9]$", var.name_prefix))
    error_message = "name_prefix must be 3-40 lowercase letters, digits, or hyphens, start with a letter, and end with a letter or digit."
  }
}

variable "documents_bucket_name" {
  description = "Globally unique S3 bucket name for private BidPilot documents."
  type        = string

  validation {
    condition     = length(var.documents_bucket_name) >= 3 && length(var.documents_bucket_name) <= 63 && can(regex("^[a-z0-9][a-z0-9.-]*[a-z0-9]$", var.documents_bucket_name)) && !can(regex("\\.\\.", var.documents_bucket_name))
    error_message = "documents_bucket_name must be a valid 3-63 character lowercase S3 bucket name."
  }
}

variable "vpc_cidr" {
  description = "Non-overlapping IPv4 /16 CIDR reserved for this isolated VPC; split into two /24 private subnets."
  type        = string
  default     = "10.40.0.0/16"

  validation {
    condition     = can(regex("/16$", var.vpc_cidr)) && can(cidrhost(var.vpc_cidr, 0))
    error_message = "vpc_cidr must be a valid IPv4 /16 CIDR."
  }
}

variable "postgres_engine_version" {
  description = "Exact PostgreSQL major.minor engine version currently supported in aws_region."
  type        = string
}

variable "db_instance_class" {
  description = "RDS PostgreSQL instance class selected for the workload and budget."
  type        = string
}

variable "db_name" {
  description = "Initial PostgreSQL database name."
  type        = string
  default     = "bidpilot"

  validation {
    condition     = can(regex("^[A-Za-z][A-Za-z0-9_]{0,62}$", var.db_name))
    error_message = "db_name must start with a letter and contain only letters, digits, or underscores."
  }
}

variable "db_master_username" {
  description = "Administrative RDS username; its generated password is stored by RDS in Secrets Manager."
  type        = string
  default     = "bidpilot_admin"

  validation {
    condition     = can(regex("^[A-Za-z][A-Za-z0-9_]{0,62}$", var.db_master_username))
    error_message = "db_master_username must start with a letter and contain only letters, digits, or underscores."
  }
}

variable "db_allocated_storage_gb" {
  description = "Initial encrypted gp3 database storage in GiB."
  type        = number
  default     = 100

  validation {
    condition     = var.db_allocated_storage_gb >= 20
    error_message = "db_allocated_storage_gb must be at least 20 GiB."
  }
}

variable "db_max_allocated_storage_gb" {
  description = "RDS storage autoscaling ceiling in GiB; use 0 to disable autoscaling, otherwise exceed allocated storage."
  type        = number
  default     = 500
}

variable "db_backup_retention_days" {
  description = "RDS automated backup retention period in days (1-35)."
  type        = number
  default     = 14

  validation {
    condition     = var.db_backup_retention_days >= 1 && var.db_backup_retention_days <= 35
    error_message = "db_backup_retention_days must be between 1 and 35."
  }
}

variable "db_multi_az" {
  description = "Deploy RDS in Multi-AZ for availability. Review the additional cost before applying."
  type        = bool
  default     = true
}

variable "db_deletion_protection" {
  description = "Prevent accidental RDS deletion. Disable only for an explicitly approved teardown."
  type        = bool
  default     = true
}

variable "db_client_cidr_blocks" {
  description = "Optional tightly scoped IPv4 CIDRs allowed to connect to PostgreSQL; empty by default."
  type        = set(string)
  default     = []
}

variable "db_client_security_group_ids" {
  description = "Optional existing security groups whose workloads may connect to PostgreSQL."
  type        = set(string)
  default     = []
}

variable "enforce_documents_vpc_endpoint" {
  description = "Deny document-object access unless requests use this VPC's S3 gateway endpoint."
  type        = bool
  default     = true
}

variable "s3_noncurrent_version_expiration_days" {
  description = "Days before noncurrent S3 document versions expire. Align with legal retention requirements."
  type        = number
  default     = 365

  validation {
    condition     = var.s3_noncurrent_version_expiration_days >= 1
    error_message = "s3_noncurrent_version_expiration_days must be at least 1."
  }
}

variable "tags" {
  description = "Additional tags to apply to supported resources."
  type        = map(string)
  default     = {}
}
