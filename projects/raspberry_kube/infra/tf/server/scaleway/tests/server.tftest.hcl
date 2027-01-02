mock_provider "scaleway" {
  mock_data "scaleway_baremetal_offer" {
    defaults = { id = "fr-par-2/11111111-1111-1111-1111-111111111111", stock = "low" }
  }
  mock_data "scaleway_baremetal_os" {
    defaults = { id = "fr-par-2/22222222-2222-2222-2222-222222222222" }
  }
  mock_resource "scaleway_iam_ssh_key" {
    defaults = { id = "33333333-3333-3333-3333-333333333333" }
  }
  mock_resource "scaleway_baremetal_server" {
    defaults = { user = "ubuntu", ipv4 = [{ address = "203.0.113.7", id = "ip", reverse = "", version = "IPv4" }] }
  }
}

variables {
  name           = "acme"
  ssh_public_key = "ssh-ed25519 AAAA"
}

run "orders_by_the_hour" {
  assert {
    condition     = data.scaleway_baremetal_offer.server.subscription_period == "hourly"
    error_message = "A proof of concept must not start a month."
  }
  assert {
    condition     = output.address == "203.0.113.7" && output.ssh_user == "ubuntu"
    error_message = "The next steps need the address and the user."
  }
}

run "orders_nothing_without_stock" {
  command = plan
  override_data {
    target = data.scaleway_baremetal_offer.server
    values = { id = "fr-par-2/11111111-1111-1111-1111-111111111111", stock = "empty" }
  }
  # A new one, because the server above exists already
  plan_options {
    replace = [scaleway_baremetal_server.server]
  }
  expect_failures = [scaleway_baremetal_server.server]
}
