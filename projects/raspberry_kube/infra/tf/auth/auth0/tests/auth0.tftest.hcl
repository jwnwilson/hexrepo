mock_provider "auth0" {
  mock_data "auth0_tenant" {
    defaults = { domain = "acme.eu.auth0.com" }
  }
  mock_data "auth0_client" {
    defaults = { client_secret = "made-up" }
  }
}

variables {
  name   = "acme"
  domain = "agents.example.org"
  names = [
    "rancher.agents.example.org", "roam.agents.example.org", "sandbox-pi-1.agents.example.org",
  ]
}

run "each_login_only_returns_to_its_own_addresses" {
  assert {
    condition = auth0_client.app["roam"].callbacks == tolist([
      "https://roam.agents.example.org/oauth2/callback",
      "https://sandbox-pi-1.agents.example.org/oauth2/callback",
    ])
    error_message = "Pi Roam and the previews, and not Rancher."
  }
  assert {
    condition     = auth0_client.app["rancher"].callbacks == tolist(["https://rancher.agents.example.org/verify-auth"])
    error_message = "Rancher has its own."
  }
  assert {
    condition     = alltrue([for app in auth0_client.app : app.grant_types == tolist(["authorization_code"])])
    error_message = "A preview's page could get a token with the others."
  }
  assert {
    condition     = output.logins["roam"].client_secret == "made-up" && output.logins["roam"].domain == "acme.eu.auth0.com"
    error_message = "The deploy needs the secret."
  }
}
