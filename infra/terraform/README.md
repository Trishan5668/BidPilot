# BidPilot AWS infrastructure

This directory is a standalone Terraform configuration for a private AWS
PostgreSQL database and document bucket. It provisions infrastructure only; it
does not deploy the BidPilot API, create an application login, configure DNS or
TLS ingress, or change application code. It makes no claim of production
readiness: the operator must select and validate account-specific values,
access controls, retention, recovery objectives, monitoring, and deployment
integration before applying.

## What it creates

- One VPC with two private subnets in the first two available AZs, no internet
  gateway, no NAT gateway, and no default internet route.
- An S3 gateway endpoint, with endpoint policy limited to the configured
  documents bucket.
- A private Secrets Manager interface endpoint for secret retrieval from
  workloads in the private subnets. Interface endpoint charges apply.
- A private S3 bucket with all four public-access-block settings enabled,
  bucket-owner-enforced object ownership, TLS-only access, enforced customer
  managed KMS encryption, versioning, a lifecycle policy, and no force-delete
  behavior. By default, object requests are also denied unless they traverse
  this VPC's S3 endpoint.
- A customer-managed KMS key for documents and a separate key for RDS and its
  RDS-managed password secret. Automatic key rotation is enabled.
- An encrypted PostgreSQL RDS instance in the private subnet group, with public
  access disabled, Multi-AZ enabled by default, automated backups, deletion
  protection, PostgreSQL log export, and RDS-managed master credentials stored
  in AWS Secrets Manager.
- Restricted application/database security groups. PostgreSQL accepts traffic
  from the generated application security group and, only if configured, the
  additional operator-specified security groups or CIDRs. The application
  security group has egress only to PostgreSQL, the S3 endpoint, and the
  Secrets Manager endpoint.
- A least-privilege S3/KMS IAM policy for an API workload role. The policy is
  not attached to a role and creates no access keys or credentials.

The RDS master credential is administrative; create a separate least-privilege
database login for the API and store its credential in an operator-managed
secret before deployment. Outputs expose the master-secret ARN, never its
password. The current application environment documentation describes explicit
S3 access-key settings; this configuration intentionally creates no long-lived
keys. Confirm the deployed API can use workload IAM credentials or provide an
approved, securely managed credential integration before connecting it.

## Operator inputs and defaults

| Variable | Required | Default | Notes |
|---|---:|---|---|
| `aws_region` | Yes | — | AWS region for all resources. |
| `documents_bucket_name` | Yes | — | Globally unique lowercase S3 bucket name. |
| `postgres_engine_version` | Yes | — | Exact currently supported PostgreSQL major/minor in the selected region. |
| `db_instance_class` | Yes | — | Select based on workload, availability, and cost requirements. |
| `name_prefix` | No | `bidpilot-prod` | Lowercase resource prefix; unique identifiers must not conflict with existing resources. |
| `vpc_cidr` | No | `10.40.0.0/16` | Must not overlap connected networks; two `/24` subnets are derived from it. |
| `db_name` | No | `bidpilot` | Initial database name. |
| `db_master_username` | No | `bidpilot_admin` | RDS generates and manages its password in Secrets Manager. |
| `db_allocated_storage_gb` | No | `100` | Initial encrypted gp3 capacity, at least 20 GiB. |
| `db_max_allocated_storage_gb` | No | `500` | RDS autoscaling ceiling; use `0` to disable, otherwise it must exceed the initial capacity. |
| `db_backup_retention_days` | No | `14` | Automated backup retention, 1–35 days. |
| `db_multi_az` | No | `true` | HA default; adds cost. |
| `db_deletion_protection` | No | `true` | Must be explicitly disabled for a planned database deletion. |
| `db_client_security_group_ids` | No | `[]` | Add only trusted workload SGs in this VPC. |
| `db_client_cidr_blocks` | No | `[]` | Add only narrowly scoped private client CIDRs; do not use `0.0.0.0/0`. |
| `enforce_documents_vpc_endpoint` | No | `true` | Object access is restricted to this VPC endpoint; disabling weakens that boundary. |
| `s3_noncurrent_version_expiration_days` | No | `365` | Review against legal and business retention requirements. |
| `tags` | No | `{}` | Additional AWS resource tags. |

Use a local untracked `terraform.tfvars` or pass values through your approved
deployment workflow. Do not put credentials, passwords, or secret values in
Terraform variables, source control, command history, or plan files.

## Initialize and review

Before initialization, establish an encrypted, access-controlled remote
Terraform state backend with locking in a separately managed state bucket.
Add the approved backend configuration (or have the deployment wrapper supply
it) before running `terraform init`; this configuration deliberately does not
choose an account-specific backend.
Do not use shared or production infrastructure with local state: state contains
resource metadata and secret identifiers and must be protected and backed up.
Restrict Terraform execution to an approved deployment identity with least
privilege.

With Terraform 1.5+ and the AWS provider 5.x installed, provide the required
variables through your approved workflow, then:

```powershell
terraform init
terraform fmt -check
terraform validate
terraform plan
```

Review the plan, region/AZ support, bucket-name availability, CIDR overlaps,
PostgreSQL engine/version and class availability, estimated cost, backup and
retention policies, and security-group sources. Apply only after those checks
and your normal change approval. This repository's task did not run `init`,
`plan`, or `apply`, and no cloud resources were provisioned.

## Outputs and application integration

`terraform output` includes VPC/subnet/security-group IDs, bucket name and ARN,
the documents IAM policy ARN, KMS key ARNs, the private database endpoint and
port, database name, and the Secrets Manager ARN for the administrative
credential. It also reports the private Secrets Manager endpoint ID. The
master secret ARN is not the password. Grant operators access
to the secret only when required; do not give the API the administrative
credential. Create a separate database role with only the permissions needed
by the application and store that login in a separately controlled secret.
The private Secrets Manager VPC endpoint allows workloads to reach the service;
it does not grant permission to read any secret.

Attach `documents_access_policy_arn` to the API workload role, then attach
`application_security_group_id` to the private API workload alongside its
separately managed ingress rules. The policy permits object read/write/delete
and use of the documents KMS key only. S3 object access is restricted to the
VPC endpoint when `enforce_documents_vpc_endpoint` is true. Do not copy
credentials from a developer profile into production.

The database has no application ingress by default beyond the generated
application security group. Add an additional SG or narrow private CIDR only
when the actual API workload requires it. This configuration does not create a
public API ingress path.

## Backup and restore runbook

### Backups and preparation

1. RDS automated backups are enabled for `db_backup_retention_days` (14 days by
   default). Verify the chosen retention satisfies policy and recovery
   objectives. RDS automated backups support point-in-time recovery within the
   retention window; they are not a substitute for longer-term retention.
2. S3 versioning retains overwritten/deleted document versions. Current
   documents transition to Standard-IA after 90 days; noncurrent versions
   transition after 30 days and expire after the configured retention period.
   Incomplete multipart uploads are aborted after 7 days. Confirm retention,
   access costs, object-size patterns, and retrieval expectations before use.
3. If longer-term or cross-region disaster recovery is required, define and test
   a separate approved backup/copy policy. This stack does not create a second
   region, vault, or independent backup account.
4. Record the deployed identifiers and approved RPO/RTO, monitor automated
   backup status and storage capacity, and periodically test recovery in an
   isolated environment. Restrict access to snapshots, S3 versions, KMS keys,
   and the RDS master secret.

### Restore PostgreSQL

1. Declare the incident, select a recovery point within the available automated
   backup window, and obtain the required change/incident approval.
2. In the AWS RDS console, choose **Restore to point in time** for the source
   instance. Restore to a new identifier, select the existing private DB subnet
   group and database security group, keep public accessibility disabled, and
   enable managed master credentials with the database KMS key. Alternatively,
   use the corresponding `restore-db-instance-to-point-in-time` AWS CLI
   operation with `--use-latest-restorable-time` or an approved restore time;
   supply identifiers as operator inputs, not committed values.
3. Wait until the restored instance is available. Verify its endpoint, engine
   version, encryption, subnet placement, security groups, backup settings,
   application schema, and representative data before directing any workload
   to it. Do not assume restored master credentials are the API login.
4. Create/verify the least-privilege application login and its approved secret.
   Update the deployment's database connection configuration through its
   secret-delivery system. Run reviewed Alembic migrations if required, then
   validate API reads/writes and tenant isolation with a controlled smoke test.
5. Keep the original instance and recovery point until the incident owner
   approves cleanup. Update Terraform to represent the chosen long-term
   instance before treating the restored resource as managed; do not overwrite
   the original resource identifier or delete either database during recovery.

### Restore an S3 document version

1. Identify the affected bucket, object key, and desired version ID from the
   S3 console or approved inventory. Verify that the version is within the
   configured retention period and the documents KMS key is enabled.
2. Recover the selected version by making it the current object version (or
   copying it to a new recovery key when audit preservation is required). Keep
   the original version history and record the recovery action. Do not
   permanently delete versions during incident response.
3. Verify that the API can read the recovered object through the VPC endpoint,
   that its metadata and application references are correct, and that
   application-level document integrity checks pass before restoring service.

## Teardown and limitations

The bucket cannot be force-destroyed, RDS deletion protection is enabled by
default, and RDS requires a final snapshot. A planned teardown therefore
requires explicit approval, removal of protected data in accordance with
retention policy, a unique final-snapshot identifier if the default already
exists, and deliberate changes to protection settings. KMS keys have a 30-day
deletion waiting period. Do not use Terraform destroy as a recovery procedure.

This configuration does not provision an API runtime, IAM role attachment,
application database user, TLS/API edge, alerting, cross-region recovery,
customer-managed state backend, or application secret integration. Validate
these dependencies and applicable organizational controls before any
production use.
