mock_provider "aws" {}

variables {
  ui_host    = "ui.example.com"
  dns_zone   = "example.com"
  ingress_ip = "203.0.113.10"
}

run "dns" {
  command = apply

  assert {
    condition     = aws_route53_record.ui.name == "ui.example.com" && aws_route53_record.ui.type == "A"
    error_message = "The UI's name must have an A record"
  }

  assert {
    condition     = aws_route53_record.ui.records == toset(["203.0.113.10"])
    error_message = "The record must point to the cluster's tunnel"
  }

  assert {
    condition     = !coalesce(aws_route53_record.ui.allow_overwrite, false)
    error_message = "An existing record must never be overwritten"
  }

  assert {
    condition = {
      for record in aws_route53_record.sandbox : record.name => record.records
      } == {
      for number in [1, 2, 3] : "sandbox-${number}.example.com" => toset(["203.0.113.10"])
    }
    error_message = "Each sandbox must point to the cluster's tunnel"
  }
}

run "rejects_a_name_outside_the_zone" {
  command = plan

  variables {
    ui_host = "ui.example.org"
  }

  expect_failures = [var.ui_host]
}

run "rejects_a_missing_address" {
  command = plan

  variables {
    ingress_ip = ""
  }

  expect_failures = [var.ingress_ip]
}
