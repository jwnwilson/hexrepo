terraform {
  required_version = ">= 1.7"

  # State stays in this folder and git ignores it. It holds no secrets.
  required_providers {
    hcloud = {
      source  = "hetznercloud/hcloud"
      version = "~> 1.50"
    }
  }
}

# Reads HCLOUD_TOKEN from the environment
provider "hcloud" {}
