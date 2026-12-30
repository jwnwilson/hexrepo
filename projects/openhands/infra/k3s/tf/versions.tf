terraform {
  required_version = ">= 1.9"

  # Separate from infra/tf, so removing one server can't affect the other.
  # backend.tf has the state's place, because Pi Roam links to this file.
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
