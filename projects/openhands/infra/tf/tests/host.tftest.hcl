mock_provider "hcloud" {
  mock_resource "hcloud_firewall" {
    defaults = { id = "1" }
  }
  mock_resource "hcloud_ssh_key" {
    defaults = { id = "2" }
  }
  mock_resource "hcloud_server" {
    defaults = { id = "3", ipv4_address = "203.0.113.10" }
  }
}
mock_provider "aws" {}

variables {
  ui_host        = "ui.example.com"
  dns_zone       = "example.com"
  ssh_public_key = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIExample test"
}

run "host" {
  command = plan

  assert {
    condition     = toset([for rule in hcloud_firewall.host.rule : rule.port if rule.direction == "in"]) == toset(["22", "443"])
    error_message = "Only SSH and HTTPS may be open"
  }

  assert {
    condition     = strcontains(hcloud_server.host.user_data, "PasswordAuthentication no") && strcontains(hcloud_server.host.user_data, "PermitRootLogin no")
    error_message = "SSH is open to every address, so it must only accept keys and never root"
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

run "dns" {
  command = apply

  assert {
    condition     = aws_route53_record.ui.name == "ui.example.com" && aws_route53_record.ui.type == "A"
    error_message = "The UI's name must have an A record"
  }

  assert {
    condition     = aws_route53_record.ui.records == toset([hcloud_server.host.ipv4_address])
    error_message = "The record must follow the server's address"
  }

  assert {
    condition     = !coalesce(aws_route53_record.ui.allow_overwrite, false)
    error_message = "An existing record must never be overwritten"
  }
}

run "rejects_a_name_outside_the_zone" {
  command = plan

  variables {
    ui_host = "ui.example.org"
  }

  expect_failures = [var.ui_host]
}
