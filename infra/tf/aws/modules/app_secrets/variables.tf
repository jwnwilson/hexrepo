variable "project" {
  description = "Project name"
  type        = string
}

variable "environment" {
  description = "Environment name"
  type        = string
}

variable "names" {
  description = "Environment variable names that need a private value"
  type        = set(string)
}
