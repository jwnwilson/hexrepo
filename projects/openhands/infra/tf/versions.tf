terraform {
  required_version = ">= 1.9"

  # State stays in this folder and git ignores it. It holds no secrets.
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.0"
    }
    hcloud = {
      source  = "hetznercloud/hcloud"
      version = "~> 1.50"
    }
  }
}

# Reads HCLOUD_TOKEN from the environment
provider "hcloud" {}

# DNS only. Uses your own AWS login, which never reaches the server
provider "aws" {
  region = "eu-west-1"
}
