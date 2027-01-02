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

variable "region" {
  type    = string
  default = "westeurope"
}

variable "size" {
  description = "Needs an x86 processor. The default has 4 cores and 32 GB"
  type        = string
  default     = "Standard_E4as_v5"
}

variable "disk_gb" {
  description = "It can grow later, but never shrink"
  type        = number
  default     = 256
}
