output "server_ip" {
  description = "Point the UI's DNS A record here"
  value       = hcloud_server.host.ipv4_address
}
