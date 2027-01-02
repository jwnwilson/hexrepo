variable "domain" {
  type = string
}

variable "zone" {
  description = "The zone that Scaleway manages. Only if it isn't the domain itself"
  type        = string
  default     = null
}

variable "names" {
  description = "Every full name, from scripts/names.sh"
  type        = set(string)

  validation {
    condition     = alltrue([for name in var.names : endswith(name, ".${coalesce(var.zone, var.domain)}")])
    error_message = "Every name must be below the zone."
  }
}

variable "address" {
  type = string
}

resource "scaleway_domain_record" "site" {
  for_each = var.names

  dns_zone = coalesce(var.zone, var.domain)
  name     = trimsuffix(each.key, ".${coalesce(var.zone, var.domain)}")
  type     = "A"
  data     = var.address
  ttl      = 300
}
