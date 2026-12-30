output "address" {
  description = "Public address of the tunnel's server. Keep it out of this public repo"
  value       = digitalocean_droplet.tunnel.ipv4_address
}
