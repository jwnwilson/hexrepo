output "ecs_secrets" {
  description = "Secret references by name, for the ECS module's secrets input"
  # <arn>:<json key>:<stage>:<version>. Naming the version changes the task
  # definition when a value is rotated, so ECS replaces the running tasks.
  value = {
    for name, version in aws_secretsmanager_secret_version.main :
    name => "${version.secret_id}:::${version.version_id}"
  }
}

output "values" {
  description = "Secret values by name, for Lambda, which can't reference secrets"
  value       = { for name, password in random_password.main : name => password.result }
  sensitive   = true
}
