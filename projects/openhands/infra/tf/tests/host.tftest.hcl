mock_provider "hcloud" {}

variables {
  admin_cidr     = "203.0.113.7/32"
  ssh_public_key = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIExample test"
}

run "host" {
  command = plan

  assert {
    condition     = toset([for rule in hcloud_firewall.host.rule : rule.port if rule.direction == "in"]) == toset(["22", "443"])
    error_message = "Only SSH and HTTPS may be open"
  }

  assert {
    condition     = alltrue([for rule in hcloud_firewall.host.rule : rule.source_ips == toset(["203.0.113.7/32"]) if rule.port == "22"])
    error_message = "SSH must only be open to admin_cidr"
  }

  assert {
    condition     = hcloud_server.host.backups
    error_message = "Backups must be on"
  }

  assert {
    condition     = hcloud_server.host.image == "ubuntu-24.04"
    error_message = "The image must be Ubuntu 24.04"
  }
}

run "rejects_ssh_open_to_everyone" {
  command = plan

  variables {
    admin_cidr = "0.0.0.0/0"
  }

  expect_failures = [var.admin_cidr]
}

run "rejects_ssh_open_to_everyone_on_ipv6" {
  command = plan

  variables {
    admin_cidr = "::/0"
  }

  expect_failures = [var.admin_cidr]
}

run "rejects_half_the_internet" {
  command = plan

  variables {
    admin_cidr = "128.0.0.0/1"
  }

  expect_failures = [var.admin_cidr]
}
