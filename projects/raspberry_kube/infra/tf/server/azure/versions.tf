terraform {
  required_version = ">= 1.9"
  # In the target's own folder, which scripts/terraform.sh names
  backend "local" {}
  required_providers {
    azurerm = {
      source  = "hashicorp/azurerm"
      version = "~> 5.16"
    }
  }
}

# Reads ARM_SUBSCRIPTION_ID, and uses your `az login` unless accounts.env has an application
provider "azurerm" {
  features {}
}
