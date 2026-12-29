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
  description = "Gemini API key for the AI agent"
  type        = string
  sensitive   = true

  validation {
    condition     = length(var.gemini_api_key) > 0
    error_message = "gemini_api_key is empty. Set TF_VAR_gemini_api_key."
  }
}

variable "logfire_write_token" {
  description = "Logfire token for sending traces"
  type        = string
  sensitive   = true

  validation {
    condition     = length(var.logfire_write_token) > 0
    error_message = "logfire_write_token is empty. Set TF_VAR_logfire_write_token."
  }
}
