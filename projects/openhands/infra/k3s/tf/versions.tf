terraform {
  required_version = ">= 1.9"

  # Separate from infra/tf, so removing one server can't affect the other.
  # State stays in this folder and git ignores it. It holds no secrets.
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.0"
    }
  }
}

# Uses your own AWS login, which never reaches the cluster
provider "aws" {
  region = "eu-west-1"
}
