mock_provider "aws" {}

variables {
  ui_host    = "ui.example.com"
  dns_zone   = "example.com"
  ingress_ip = "203.0.113.10"
}

run "sandboxes" {
  command = apply

  assert {
    condition = {
      for record in aws_route53_record.sandbox : record.name => record.records
      } == {
      for number in [1, 2, 3] : "sandbox-${number}.example.com" => toset(["203.0.113.10"])
    }
    error_message = "Each sandbox must point to the cluster's tunnel"
  }
}
