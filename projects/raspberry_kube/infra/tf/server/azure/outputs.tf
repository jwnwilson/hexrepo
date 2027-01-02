# Every folder beside this one has exactly these outputs. Nothing else reads a provider.
output "address" {
  value = azurerm_public_ip.address.ip_address
}

output "ssh_user" {
  value = azurerm_linux_virtual_machine.server.admin_username
}

output "blocked_addresses" {
  description = "Azure's service that gives a server its settings, and the public address, which the server itself doesn't know"
  value       = ["168.63.129.16", azurerm_public_ip.address.ip_address]
}
