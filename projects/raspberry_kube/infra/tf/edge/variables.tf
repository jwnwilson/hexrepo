variable "ssh_key_fingerprint" {
  description = "Your SSH key, already added to DigitalOcean. The Makefile reads it from this computer"
  type        = string

  validation {
    condition     = can(regex("^([0-9a-f]{2}:){15}[0-9a-f]{2}$", var.ssh_key_fingerprint))
    error_message = "ssh_key_fingerprint must be the key's MD5 fingerprint, like 00:11:22..."
  }
}
