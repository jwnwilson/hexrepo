/* general */

variable "aws_region" {
  default = "eu-west-1"
}

variable "aws_access_key" {
}

variable "aws_secret_key" {
}

variable "project" {
  default = "aipet"
}

variable "docker_tag_container" {
  default = "latest"
}

variable "docker_tag_serverless" {
  default = "latest"
}

variable "domain" {
  default = "jwnwilson.co.uk"
}

variable "api_subdomain" {
  default = "aipet"
}

variable "api_repo" {
  description = "Name of container image repository"
  default     = "aipet_api"
}

variable "gemini_api_key" {
  description = "Gemini API key. If empty, pet recommendations fail but the rest of the API works."
  type        = string
  sensitive   = true
  default     = ""
}

variable "logfire_write_token" {
  description = "Logfire token. If empty, no traces are sent."
  type        = string
  sensitive   = true
  default     = ""
}
