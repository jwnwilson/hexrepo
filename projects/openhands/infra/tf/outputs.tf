output "server_ip" {
  description = "Address of the server"
  value       = hcloud_server.host.ipv4_address
}
