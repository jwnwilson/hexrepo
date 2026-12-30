output "repository_url" {
  description = "ECR repository URL — used by scripts/build-images.sh"
  value       = module.ecr.repository_url
}

output "repository_arn" {
  description = "ECR repository ARN"
  value       = module.ecr.repository_arn
}

output "ecr_push_policy_arn" {
  description = "IAM policy ARN granting ECR push — attach to your CI/CD role"
  value       = module.ecr.ecr_push_policy_arn
}

output "docker_login_command" {
  description = "Command to authenticate Docker with ECR before pushing"
  value       = "aws ecr get-login-password --region ${var.aws_region} | docker login --username AWS --password-stdin ${module.ecr.repository_url}"
}

output "proxy_repository_url" {
  description = "ECR URL for the proxy API image, used by scripts/build-images.sh"
  value       = module.ecr_proxy.repository_url
}

output "inference_repository_url" {
  description = "ECR URL for the inference worker image, used by scripts/build-images.sh"
  value       = module.ecr_inference.repository_url
}

output "training_repository_url" {
  description = "ECR URL for the training image, used by scripts/build-images.sh"
  value       = module.ecr_training.repository_url
}

output "export_repository_url" {
  description = "ECR URL for the export image, used by scripts/build-images.sh"
  value       = module.ecr_export.repository_url
}

output "runpod_repository_uri" {
  description = "ECR Public URI for the RunPod training image, used by scripts/build-images.sh"
  value       = module.ecr_public_runpod.repository_uri
}

output "github_actions_role_arn" {
  description = "IAM role ARN for GitHub Actions OIDC, used by .github/workflows/llm_training_service.yaml"
  value       = module.iam.github_actions_role_arn
}

output "llm_api_aws_access_key_id" {
  description = "Access key ID for the llm-api app IAM user. The app reads it from llm-api-secrets"
  value       = module.iam.llm_api_aws_access_key_id
}

output "llm_api_aws_secret_access_key" {
  description = "Secret access key for the llm-api app IAM user. The app reads it from llm-api-secrets"
  value       = module.iam.llm_api_aws_secret_access_key
  sensitive   = true
}

output "kaggle_training_aws_access_key_id" {
  description = "Access key ID for the Kaggle training IAM user. The app reads it from llm-api-secrets"
  value       = module.iam.kaggle_training_aws_access_key_id
}

output "kaggle_training_aws_secret_access_key" {
  description = "Secret access key for the Kaggle training IAM user. The app reads it from llm-api-secrets"
  value       = module.iam.kaggle_training_aws_secret_access_key
  sensitive   = true
}

output "llm_api_fqdn" {
  description = "DNS name for the llm-api LLM API"
  value       = module.dns.fqdn
}

output "ui_bucket_name" {
  description = "S3 bucket for the UI, used by .github/workflows/llm_ui.yaml"
  value       = module.s3_ui.bucket_name
}

output "ui_distribution_id" {
  description = "CloudFront distribution ID for the UI, used by .github/workflows/llm_ui.yaml"
  value       = module.s3_ui.distribution_id
}

output "ui_fqdn" {
  description = "Public URL for the UI"
  value       = module.dns.ui_fqdn
}
