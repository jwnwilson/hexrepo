mock_provider "scaleway" {}

variables {
  domain  = "agents.example.org"
  names   = ["roam.agents.example.org", "rancher.agents.example.org"]
  address = "203.0.113.7"
}

run "names_are_relative_to_the_zone" {
  assert {
    condition     = scaleway_domain_record.site["roam.agents.example.org"].name == "roam"
    error_message = "Scaleway adds the zone to the name itself."
  }
}

run "the_zone_can_be_above_the_domain" {
  variables {
    zone = "example.org"
  }
  assert {
    condition     = scaleway_domain_record.site["roam.agents.example.org"].name == "roam.agents"
    error_message = "The rest of the domain belongs in the name."
  }
}

run "refuses_another_zone" {
  command = plan
  variables {
    zone = "another.org"
  }
  expect_failures = [var.names]
}
