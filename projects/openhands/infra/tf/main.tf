locals {
  anywhere = ["0.0.0.0/0", "::/0"]
}

resource "hcloud_ssh_key" "admin" {
  name       = "openhands-admin"
  public_key = var.ssh_public_key
}

resource "hcloud_firewall" "host" {
  name = "openhands"

  rule {
    description = "HTTPS, behind the Auth0 login"
    direction   = "in"
    protocol    = "tcp"
    port        = "443"
    source_ips  = local.anywhere
  }

  rule {
    description = "SSH, by key only. The admin's address changes"
    direction   = "in"
    protocol    = "tcp"
    port        = "22"
    source_ips  = local.anywhere
  }
}

resource "hcloud_server" "host" {
  name         = "openhands"
  image        = "ubuntu-24.04"
  server_type  = var.server_type
  location     = var.location
  backups      = true
  firewall_ids = [hcloud_firewall.host.id]
  ssh_keys     = [hcloud_ssh_key.admin.id]
  user_data    = templatefile("${path.module}/../host/cloud-init.yaml", { ssh_public_key = var.ssh_public_key })

  lifecycle {
    # Changing either would replace the server and everything on it
    ignore_changes = [ssh_keys, user_data]
  }
}
