output "vpc_id" {
  description = "ID of the isolated VPC."
  value       = aws_vpc.main.id
}

output "private_subnet_ids" {
  description = "Two private subnet IDs used by the RDS subnet group and private workloads."
  value       = aws_subnet.private[*].id
}

output "availability_zones" {
  description = "Availability zones used for the private subnets."
  value       = local.availability_zones
}

output "application_security_group_id" {
  description = "Attach to the private API workload alongside its separately managed ingress security group."
  value       = aws_security_group.application.id
}

output "database_security_group_id" {
  description = "Security group attached to PostgreSQL."
  value       = aws_security_group.database.id
}

output "documents_bucket_name" {
  description = "Private S3 bucket name; configure backend STORAGE_BUCKET with this value."
  value       = aws_s3_bucket.documents.id
}

output "documents_bucket_arn" {
  description = "ARN of the private S3 document bucket."
  value       = aws_s3_bucket.documents.arn
}

output "documents_access_policy_arn" {
  description = "Attach this policy to the API workload IAM role for bucket access; it does not create credentials."
  value       = aws_iam_policy.documents_access.arn
}

output "documents_kms_key_arn" {
  description = "Customer-managed KMS key ARN for S3 document encryption."
  value       = aws_kms_key.documents.arn
}

output "s3_vpc_endpoint_id" {
  description = "S3 gateway endpoint ID associated with the private route table."
  value       = aws_vpc_endpoint.s3.id
}

output "secrets_manager_vpc_endpoint_id" {
  description = "Private Secrets Manager interface endpoint ID for application workloads."
  value       = aws_vpc_endpoint.secrets_manager.id
}

output "database_endpoint_address" {
  description = "Private PostgreSQL endpoint address; not reachable from the public internet."
  value       = aws_db_instance.postgres.address
}

output "database_port" {
  description = "PostgreSQL listener port."
  value       = aws_db_instance.postgres.port
}

output "database_name" {
  description = "Initial PostgreSQL database name."
  value       = aws_db_instance.postgres.db_name
}

output "database_master_secret_arn" {
  description = "RDS-managed Secrets Manager ARN for the administrative master password. Do not use as the application login."
  value       = aws_db_instance.postgres.master_user_secret[0].secret_arn
}

output "database_kms_key_arn" {
  description = "Customer-managed KMS key ARN for RDS storage and the managed master-password secret."
  value       = aws_kms_key.database.arn
}
