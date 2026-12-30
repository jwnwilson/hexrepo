mock_provider "aws" {}

variables {
  dns_zone   = "example.com"
  ingress_ip = "203.0.113.10"
}

run "only_names_under_k3s_reach_the_cluster" {
  command = apply

  assert {
    condition     = aws_route53_record.apps.name == "*.k3s.example.com"
    error_message = "A wider wildcard would send the whole domain's unused names to the cluster"
  }

  assert {
    condition     = aws_route53_record.apps.records == toset(["203.0.113.10"])
    error_message = "The record must point to the cluster's tunnel"
  }

  assert {
    condition     = aws_route53_record.rancher.name == "rancher.example.com" && aws_route53_record.rancher.records == toset(["203.0.113.10"])
    error_message = "kubectl and GitHub's deploys reach the cluster through Rancher's name"
  }
}

run "rejects_a_missing_address" {
  command = plan

  variables {
    ingress_ip = ""
  }

  expect_failures = [var.ingress_ip]
}
