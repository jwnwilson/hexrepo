variable "name" {
  description = "The server's name, which also becomes its host name"
  type        = string
}

variable "ssh_public_key" {
  description = "Who may sign in to the server"
  type        = string
}

variable "exists" {
  description = "Whether this has made the server already, so the stock doesn't matter"
  type        = bool
  default     = false
}

variable "zone" {
  type    = string
  default = "fr-par-2"
}

variable "offer" {
  description = "A whole machine with two disks. The default has 6 cores and 32 GB"
  type        = string
  default     = "EM-A610R-NVMe"
}

variable "billing" {
  description = "hourly, or monthly, which has a fee of one more month at the start. So that is only cheaper after about four weeks"
  type        = string
  default     = "hourly"

  validation {
    condition     = contains(["hourly", "monthly"], var.billing)
    error_message = "billing must be hourly or monthly."
  }
}

variable "os" {
  description = "Needs Linux 6.3 or newer. The names are in Scaleway's console"
  type        = object({ name = string, version = string })
  default = {
    name    = "Ubuntu"
    version = "24.04 LTS (Noble Numbat)"
  }
}
