variable "dns_zone" {
  description = "Existing Route 53 zone that holds ui_host"
  type        = string
  default     = "jwnwilson.co.uk"
}

variable "ui_host" {
  description = "Web address of the UI. The Makefile reads it from .env.k3s"
  type        = string

  validation {
    condition     = endswith(var.ui_host, ".${var.dns_zone}")
    error_message = "ui_host must be a name inside dns_zone."
  }
}

variable "ingress_ip" {
  description = "Public address of the cluster's tunnel. The Makefile reads it from the cluster"
  type        = string

  validation {
    condition     = can(cidrhost("${var.ingress_ip}/32", 0))
    error_message = "ingress_ip must be an IPv4 address."
  }
}
