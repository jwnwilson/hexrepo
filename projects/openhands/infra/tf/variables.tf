variable "ssh_public_key" {
  description = "Public half of the key you use to reach the server"
  type        = string
}

variable "server_type" {
  description = "Hetzner size. cx23 has 2 CPUs and 4 GB, enough for small tasks but not for browser tests"
  type        = string
  default     = "cx23"
}

variable "location" {
  description = "Hetzner location: nbg1, fsn1 or hel1"
  type        = string
  default     = "fsn1"
}

variable "dns_zone" {
  description = "Existing Route 53 zone that holds ui_host"
  type        = string
  default     = "jwnwilson.co.uk"
}

variable "ui_host" {
  description = "Web address of the UI. The Makefile reads it from .env.host"
  type        = string

  validation {
    condition     = endswith(var.ui_host, ".${var.dns_zone}")
    error_message = "ui_host must be a name inside dns_zone."
  }
}
