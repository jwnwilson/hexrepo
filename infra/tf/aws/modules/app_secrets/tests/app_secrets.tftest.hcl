mock_provider "aws" {}

variables {
  project     = "example"
  environment = "default"
  names       = ["SECRET_KEY", "SESSION_SECRET"]
}

run "creates_a_private_value_for_each_name" {
  assert {
    condition     = aws_secretsmanager_secret.main["SECRET_KEY"].name == "example-default-secret-key"
    error_message = "Secret name should be <project>-<environment>-<name>"
  }

  assert {
    condition     = length(random_password.main["SECRET_KEY"].result) == 64
    error_message = "Secrets should be 64 characters long"
  }

  assert {
    condition     = random_password.main["SECRET_KEY"].result != random_password.main["SESSION_SECRET"].result
    error_message = "Each secret needs its own value"
  }

  assert {
    condition     = toset(keys(output.ecs_secrets)) == var.names && toset(keys(output.values)) == var.names
    error_message = "Outputs should be keyed by environment variable name"
  }

  assert {
    condition = output.ecs_secrets["SECRET_KEY"] == join(":", [
      aws_secretsmanager_secret.main["SECRET_KEY"].id,
      "",
      "",
      aws_secretsmanager_secret_version.main["SECRET_KEY"].version_id,
    ])
    error_message = "ECS must reference the exact version, so a new value starts new tasks"
  }
}
