variable "dns_zone" {
  description = "Existing Route 53 zone"
  type        = string
  default     = "jwnwilson.co.uk"
}

variable "ingress_ip" {
  description = "Public address of the cluster's tunnel. The Makefile reads it from the cluster"
  type        = string

  validation {
    condition     = can(cidrhost("${var.ingress_ip}/32", 0))
    error_message = "ingress_ip must be an IPv4 address."
  }
}
