mock_provider "azurerm" {
  mock_resource "azurerm_subnet" {
    defaults = { id = "/subscriptions/1/resourceGroups/acme/providers/Microsoft.Network/virtualNetworks/acme/subnets/acme" }
  }
  mock_resource "azurerm_public_ip" {
    defaults = {
      id         = "/subscriptions/1/resourceGroups/acme/providers/Microsoft.Network/publicIPAddresses/acme"
      ip_address = "203.0.113.7"
    }
  }
  mock_resource "azurerm_network_interface" {
    defaults = { id = "/subscriptions/1/resourceGroups/acme/providers/Microsoft.Network/networkInterfaces/acme" }
  }
  mock_resource "azurerm_network_security_group" {
    defaults = { id = "/subscriptions/1/resourceGroups/acme/providers/Microsoft.Network/networkSecurityGroups/acme" }
  }
}

variables {
  name = "acme"
  # Azure's provider reads it, so it must be a real one. Its private half was thrown away
  ssh_public_key  = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIAaiN3H6lxw/BlBMF4iz0ocxHviDbsa5FpLCLacA4QTr"
  admin_addresses = ["198.51.100.7/32"]
}

run "opens_only_what_people_need" {
  assert {
    condition = jsonencode({
      for rule in azurerm_network_security_group.firewall.security_rule :
      rule.name => [sort(rule.destination_port_ranges), sort(rule.source_address_prefixes)]
      }) == jsonencode({
      web   = [["443", "80"], ["0.0.0.0/0"]]
      admin = [["22", "6443"], ["198.51.100.7/32"]]
    })
    error_message = "Only websites are for everybody. SSH and the Kubernetes API are for ADMIN_ADDRESSES."
  }
  assert {
    condition     = length(azurerm_linux_virtual_machine.server.identity) == 0
    error_message = "Agents could use the server's own login to Azure."
  }
}

run "tells_the_next_steps_what_to_use_and_block" {
  assert {
    condition     = output.address == "203.0.113.7" && output.ssh_user == "ubuntu"
    error_message = "The next steps need the address and the user."
  }
  assert {
    condition     = toset(output.blocked_addresses) == toset(["168.63.129.16", "203.0.113.7"])
    error_message = "Agents could reach the server's settings, or its own ports from outside."
  }
}

run "needs_somebody_who_may_sign_in" {
  command = plan
  variables {
    admin_addresses = []
  }
  expect_failures = [var.admin_addresses]
}

run "keeps_the_server_when_the_target_or_its_settings_change" {
  command = plan
  variables {
    name    = "renamed"
    exists  = true
    size    = "Standard_E8as_v5"
    disk_gb = 128
  }
  assert {
    condition = (
      azurerm_resource_group.all.name == "acme-cluster" &&
      azurerm_linux_virtual_machine.server.name == "acme" &&
      azurerm_linux_virtual_machine.server.size == "Standard_E4as_v5" &&
      azurerm_linux_virtual_machine.server.os_disk[0].disk_size_gb == 256
    )
    error_message = "This would erase the server, or switch it off."
  }
}

run "says_that_another_region_needs_a_new_start" {
  command = plan
  variables {
    region = "North Europe"
  }
  expect_failures = [azurerm_resource_group.all]
}

run "refuses_a_name_that_no_server_can_have" {
  command = plan
  variables {
    name = "acme_prod"
  }
  expect_failures = [azurerm_linux_virtual_machine.server]
}
