# Generates private values for an app and keeps them in Secrets Manager.
# To rotate one: terraform apply -replace='module.<name>.random_password.main["<KEY>"]'
# That starts new ECS tasks but doesn't wait for them. Check each service that uses it:
#   aws ecs wait services-stable --cluster <cluster> --services <service>
terraform {
  required_providers {
    aws = {
      source = "hashicorp/aws"
    }
    random = {
      source = "hashicorp/random"
    }
  }
}

resource "random_password" "main" {
  for_each = var.names

  length  = 64
  special = false
}

resource "aws_secretsmanager_secret" "main" {
  for_each = var.names

  name = "${var.project}-${var.environment}-${replace(lower(each.key), "_", "-")}"
}

resource "aws_secretsmanager_secret_version" "main" {
  for_each = var.names

  secret_id     = aws_secretsmanager_secret.main[each.key].id
  secret_string = random_password.main[each.key].result

  # Running tasks reference the old version until the new one is in use
  lifecycle {
    create_before_destroy = true
  }
}
