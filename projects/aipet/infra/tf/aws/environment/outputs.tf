output "ecr_repository_url" {
  description = "ECR repository that .github/workflows/aipet.yaml pushes to"
  value       = module.ecr.repository_url
}

output "github_actions_role_arn" {
  description = "IAM role of the old jwnwilson/aipet repo. hexrepo doesn't use it"
  value       = module.iam.github_actions_role_arn
}

output "client_bucket_name" {
  description = "S3 bucket for the game client, used by .github/workflows/aipet.yaml"
  value       = module.s3_client.bucket_name
}

output "client_distribution_id" {
  description = "CloudFront distribution of the game client, used by .github/workflows/aipet.yaml"
  value       = module.s3_client.distribution_id
}


output "client_fqdn" {
  value = module.dns.client_fqdn
}

output "server_fqdn" {
  value = module.dns.server_fqdn
}

