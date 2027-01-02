variable "name" {
  type = string
}

variable "domain" {
  type = string
}

variable "names" {
  description = "Every full name, from scripts/names.sh"
  type        = set(string)
}

locals {
  rancher = "rancher.${var.domain}"
  callbacks = {
    # Pi Roam and the previews share a login. Each address is written out, because a
    # wildcard would also accept one that somebody else controls
    roam    = sort([for name in var.names : "https://${name}/oauth2/callback" if name != local.rancher])
    rancher = ["https://${local.rancher}/verify-auth"]
  }
}

resource "auth0_client" "app" {
  for_each = local.callbacks

  name            = "${var.name} ${each.key}"
  app_type        = "regular_web"
  oidc_conformant = true
  callbacks       = each.value
  # Without "implicit", which could give a preview's page a token
  grant_types = ["authorization_code"]

  # Where "Sign out" ends
  allowed_logout_urls = each.key == "roam" ? ["https://roam.${var.domain}"] : []

  jwt_configuration {
    alg = "RS256"
  }
}

# Where people sign in
data "auth0_tenant" "current" {}

data "auth0_client" "app" {
  for_each  = auth0_client.app
  client_id = each.value.client_id
}
