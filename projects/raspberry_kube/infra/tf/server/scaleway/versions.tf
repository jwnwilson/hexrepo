terraform {
  required_version = ">= 1.9"
  # In the target's own folder, which scripts/terraform.sh names
  backend "local" {}
  required_providers {
    scaleway = {
      source  = "scaleway/scaleway"
      version = "~> 2.97"
    }
  }
}

# Reads SCW_ACCESS_KEY, SCW_SECRET_KEY and SCW_DEFAULT_PROJECT_ID
provider "scaleway" {
  zone = var.zone
}
