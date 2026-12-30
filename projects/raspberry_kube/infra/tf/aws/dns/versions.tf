terraform {
  required_version = ">= 1.9"

  backend "s3" {
    region = "eu-west-1"
    bucket = "hexrepo-jwn"
    key    = "raspberry_kube-dns.tfstate"
  }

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
