# A file of its own, because dns.tftest.hcl is OpenHands'
mock_provider "aws" {}

variables {
  ui_host    = "ui.example.com"
  dns_zone   = "example.com"
  ingress_ip = "203.0.113.10"
}

# All five, whatever infra/app/sandbox-defaults says, so changing it needs no Terraform
run "previews" {
  command = apply

  assert {
    condition = {
      for record in aws_route53_record.preview : record.name => record.records
      } == {
      for number in range(1, 6) : "sandbox-pi-${number}.example.com" => toset(["203.0.113.10"])
    }
    error_message = "Each preview must point to the cluster's tunnel"
  }

  assert {
    condition = alltrue([
      for record in aws_route53_record.preview :
      record.type == "A" && !coalesce(record.allow_overwrite, false)
    ])
    error_message = "An existing record must never be overwritten"
  }
}
