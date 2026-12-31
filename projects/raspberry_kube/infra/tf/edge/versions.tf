terraform {
  required_version = ">= 1.9"

  backend "s3" {
    region = "eu-west-1"
    bucket = "hexrepo-jwn"
    key    = "raspberry_kube-edge.tfstate"
  }

  required_providers {
    digitalocean = {
      source  = "digitalocean/digitalocean"
      version = "~> 2.0"
    }
  }
}

# Reads DIGITALOCEAN_TOKEN from the environment
provider "digitalocean" {}
