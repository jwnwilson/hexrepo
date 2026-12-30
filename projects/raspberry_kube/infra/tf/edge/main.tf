locals {
  anywhere = ["0.0.0.0/0", "::/0"]
}

# The public end of the tunnel. `make tunnel-server` installs frp on it.
resource "digitalocean_droplet" "tunnel" {
  name     = "frp-tunnel"
  region   = "lon1"
  size     = "s-1vcpu-512mb-10gb"
  image    = "ubuntu-24-04-x64"
  ssh_keys = [var.ssh_key_fingerprint]

  lifecycle {
    # Both only matter for a new server. Changing either would replace this one,
    # and take every site offline.
    ignore_changes = [image, ssh_keys]
  }
}

# The same ports as the server's own firewall, which install.sh sets
resource "digitalocean_firewall" "tunnel" {
  name        = "frp-tunnel"
  droplet_ids = [digitalocean_droplet.tunnel.id]

  # SSH by key only, visitors, and the cluster's end of the tunnel
  dynamic "inbound_rule" {
    for_each = ["22", "80", "443", "7000"]
    content {
      protocol         = "tcp"
      port_range       = inbound_rule.value
      source_addresses = local.anywhere
    }
  }

  # Without these, DigitalOcean blocks everything the server sends
  dynamic "outbound_rule" {
    for_each = ["tcp", "udp"]
    content {
      protocol              = outbound_rule.value
      port_range            = "all"
      destination_addresses = local.anywhere
    }
  }

  outbound_rule {
    protocol              = "icmp"
    destination_addresses = local.anywhere
  }
}
