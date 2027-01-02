data "scaleway_baremetal_offer" "server" {
  zone                = var.zone
  name                = var.offer
  subscription_period = var.billing
}

data "scaleway_baremetal_os" "server" {
  zone    = var.zone
  name    = var.os.name
  version = var.os.version
}

resource "scaleway_iam_ssh_key" "owner" {
  name       = var.name
  public_key = var.ssh_public_key
}

# Costs money from here. Scaleway mirrors the two disks unless told otherwise.
resource "scaleway_baremetal_server" "server" {
  name        = var.name
  hostname    = var.name
  zone        = var.zone
  offer       = data.scaleway_baremetal_offer.server.id
  os          = data.scaleway_baremetal_os.server.id
  ssh_key_ids = [scaleway_iam_ssh_key.owner.id]

  lifecycle {
    # A change to these would order another server, or erase this one
    ignore_changes = [offer, os, ssh_key_ids]

    precondition {
      condition     = var.exists || data.scaleway_baremetal_offer.server.stock != "empty"
      error_message = "${var.offer} is out of stock in ${var.zone}. Choose another zone or offer in server.tfvars. Nothing was ordered."
    }
  }
}
