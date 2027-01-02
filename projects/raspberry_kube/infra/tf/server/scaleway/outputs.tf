# Every folder beside this one has exactly these outputs. Nothing else reads a provider.
output "address" {
  value = scaleway_baremetal_server.server.ipv4[0].address
}

output "ssh_user" {
  value = scaleway_baremetal_server.server.user
}

output "blocked_addresses" {
  description = "Besides the server's own, which agents may not reach. Such as a cloud's internal services"
  value       = []
}
