variable "name" {
  description = "The server's name, which also becomes its host name"
  type        = string
}

variable "ssh_public_key" {
  description = "Who may sign in to the server"
  type        = string
}

variable "admin_addresses" {
  description = "Who may use SSH and the Kubernetes API"
  type        = list(string)

  validation {
    condition     = length(var.admin_addresses) > 0
    error_message = "ADMIN_ADDRESSES is empty, so nobody could set up the server."
  }
}

variable "exists" {
  description = "Whether this has made the server already, so its name doesn't matter"
  type        = bool
  default     = false
}

variable "region" {
  type    = string
  default = "westeurope"
}

variable "size" {
  description = "Only for a new server. Needs an x86 processor. The default has 4 cores and 32 GB"
  type        = string
  default     = "Standard_E4as_v5"
}

variable "disk_gb" {
  description = "Only for a new server"
  type        = number
  default     = 256
}
