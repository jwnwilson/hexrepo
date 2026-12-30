mock_provider "digitalocean" {
  mock_resource "digitalocean_droplet" {
    defaults = {
      id = "1"
    }
  }
}

variables {
  ssh_key_fingerprint = "00:11:22:33:44:55:66:77:88:99:aa:bb:cc:dd:ee:ff"
}

run "a_new_server_can_be_reached_and_set_up" {
  command = apply

  assert {
    condition     = digitalocean_droplet.tunnel.ssh_keys == toset([var.ssh_key_fingerprint])
    error_message = "Without your key, DigitalOcean emails a password and frp can't be installed"
  }

  assert {
    condition     = toset([for rule in digitalocean_firewall.tunnel.inbound_rule : rule.port_range]) == toset(["22", "80", "443", "7000"])
    error_message = "SSH, visitors and the cluster need exactly these ports"
  }

  # DigitalOcean blocks everything a firewall doesn't list, in both directions
  assert {
    condition     = toset([for rule in digitalocean_firewall.tunnel.outbound_rule : rule.protocol]) == toset(["tcp", "udp", "icmp"])
    error_message = "The server couldn't install frp or its own security updates"
  }
}

run "rejects_a_missing_key" {
  command = plan

  variables {
    ssh_key_fingerprint = ""
  }

  expect_failures = [var.ssh_key_fingerprint]
}
