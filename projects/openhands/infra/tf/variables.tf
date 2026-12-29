variable "admin_cidr" {
  description = "Your own address range, the only one allowed to use SSH, such as 203.0.113.7/32"
  type        = string

  validation {
    condition     = can(cidrhost(var.admin_cidr, 0)) && try(tonumber(split("/", var.admin_cidr)[1]) >= 16, false)
    error_message = "admin_cidr must be a valid range no wider than /16."
  }
}

variable "ssh_public_key" {
  description = "Public half of the key you use to reach the server"
  type        = string
}

variable "server_type" {
  description = "Hetzner size. cx43 has 8 vCPU and 16 GB"
  type        = string
  default     = "cx43"
}

variable "location" {
  description = "Hetzner location: nbg1, fsn1 or hel1"
  type        = string
  default     = "nbg1"
}
