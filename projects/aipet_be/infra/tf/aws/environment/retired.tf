# Retired on 2026-12-30: see "Retired" in AGENTS.md at the root of the repo.
# Applying this folder creates AWS resources that cost money, so Terraform refuses to.
# To use it again, the owner passes -var allow_retired_infra=true to plan or apply.
variable "allow_retired_infra" {
  description = "Set to true to use this retired infrastructure again"
  type        = bool
  default     = false

  validation {
    condition     = var.allow_retired_infra
    error_message = "This infrastructure is retired, and creating it again costs money. Only the owner may turn it back on: see \"Retired\" in AGENTS.md."
  }
}
