locals {
  open = {
    web   = { priority = 100, ports = ["80", "443"], from = ["0.0.0.0/0"] }
    admin = { priority = 110, ports = ["22", "6443"], from = var.admin_addresses }
  }
}

# Everything is in here, and nothing else should be
resource "azurerm_resource_group" "all" {
  name     = "${var.name}-cluster"
  location = var.region

  lifecycle {
    # A change to these would delete the server and make a new one
    ignore_changes = [name, location]

    postcondition {
      condition     = self.location == lower(replace(var.region, " ", ""))
      error_message = "This target is in ${self.location} already. To move it to ${var.region}, run make down first, which deletes everything."
    }
  }
}

resource "azurerm_virtual_network" "network" {
  name                = "cluster"
  location            = azurerm_resource_group.all.location
  resource_group_name = azurerm_resource_group.all.name
  # Apart from what K3s uses for pods and services, 10.42 and 10.43
  address_space = ["10.90.0.0/24"]
}

resource "azurerm_subnet" "network" {
  name                 = "cluster"
  resource_group_name  = azurerm_resource_group.all.name
  virtual_network_name = azurerm_virtual_network.network.name
  address_prefixes     = ["10.90.0.0/24"]
}

resource "azurerm_public_ip" "address" {
  name                = "address"
  location            = azurerm_resource_group.all.location
  resource_group_name = azurerm_resource_group.all.name
  sku                 = "Standard"
  allocation_method   = "Static"
}

# Azure refuses whatever no rule allows. The server's own firewall has the same rules
resource "azurerm_network_security_group" "firewall" {
  name                = "cluster"
  location            = azurerm_resource_group.all.location
  resource_group_name = azurerm_resource_group.all.name

  dynamic "security_rule" {
    for_each = local.open
    content {
      name                       = security_rule.key
      priority                   = security_rule.value.priority
      direction                  = "Inbound"
      access                     = "Allow"
      protocol                   = "Tcp"
      source_address_prefixes    = security_rule.value.from
      source_port_range          = "*"
      destination_address_prefix = "*"
      destination_port_ranges    = security_rule.value.ports
    }
  }
}

resource "azurerm_network_interface" "network" {
  name                = "cluster"
  location            = azurerm_resource_group.all.location
  resource_group_name = azurerm_resource_group.all.name

  ip_configuration {
    name                          = "public"
    subnet_id                     = azurerm_subnet.network.id
    private_ip_address_allocation = "Dynamic"
    public_ip_address_id          = azurerm_public_ip.address.id
  }
}

resource "azurerm_network_interface_security_group_association" "firewall" {
  network_interface_id      = azurerm_network_interface.network.id
  network_security_group_id = azurerm_network_security_group.firewall.id
}

# Most of the cost starts here. It has no Azure identity, so an agent finds no login on it.
resource "azurerm_linux_virtual_machine" "server" {
  name                  = var.name
  location              = azurerm_resource_group.all.location
  resource_group_name   = azurerm_resource_group.all.name
  size                  = var.size
  network_interface_ids = [azurerm_network_interface.network.id]
  admin_username        = "ubuntu"

  admin_ssh_key {
    username   = "ubuntu"
    public_key = var.ssh_public_key
  }

  os_disk {
    caching              = "ReadWrite"
    storage_account_type = "StandardSSD_LRS"
    disk_size_gb         = var.disk_gb
  }

  source_image_reference {
    publisher = "Canonical"
    offer     = "ubuntu-24_04-lts"
    sku       = "server"
    version   = "latest"
  }

  # Never without its rules
  depends_on = [azurerm_network_interface_security_group_association.firewall]

  lifecycle {
    # A change to most of these would erase the server and make another. Azure switches it
    # off to change its size or disk, and leaves it off if it then refuses
    ignore_changes = [
      name, computer_name, admin_ssh_key, source_image_reference, size, os_disk[0].disk_size_gb,
    ]

    precondition {
      condition     = var.exists || can(regex("^[a-zA-Z0-9]([a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?$", var.name))
      error_message = "The target's folder names the server, so use only letters, digits and hyphens for it."
    }
  }
}
