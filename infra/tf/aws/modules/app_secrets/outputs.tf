output "arns" {
  description = "Secret ARNs by name, for the ECS module's secrets input"
  # A secret's id is its ARN. Read from the version so ECS never starts before a value exists
  value = { for name, version in aws_secretsmanager_secret_version.main : name => version.secret_id }
}

output "values" {
  description = "Secret values by name, for Lambda, which can't reference secrets"
  value       = { for name, password in random_password.main : name => password.result }
  sensitive   = true
}
