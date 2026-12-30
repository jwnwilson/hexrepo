variable "aws_region" {
  description = "AWS region for the ECR repository"
  type        = string
  default     = "us-east-1"
}

variable "repo_name" {
  description = "ECR repository name"
  type        = string
  default     = "llm-api"
}

variable "image_retention_count" {
  description = "Number of tagged images to retain before expiring older ones"
  type        = number
  default     = 10
}

variable "github_repo" {
  description = "GitHub repository in owner/name format — its jobs in the production environment may use the role"
  type        = string
}

variable "s3_bucket" {
  description = "S3 bucket name used to store models — grants the GitHub Actions role read access"
  type        = string
  default     = "aipet-jwn"
}

variable "vps_ip" {
  description = "Public address of the cluster's tunnel, for the DNS records. The Makefile reads it from the cluster"
  type        = string
}
