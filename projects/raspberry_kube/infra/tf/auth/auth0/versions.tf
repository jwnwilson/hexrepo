terraform {
  required_version = ">= 1.9"
  # In the target's own folder, which scripts/terraform.sh names. It holds the secrets
  backend "local" {}
  required_providers {
    auth0 = {
      source  = "auth0/auth0"
      version = "~> 1.66"
    }
  }
}

# Reads AUTH0_DOMAIN, AUTH0_CLIENT_ID and AUTH0_CLIENT_SECRET: an application with
# the permissions in docs/new-target.md
provider "auth0" {}
