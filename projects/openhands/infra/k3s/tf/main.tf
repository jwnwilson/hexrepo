data "aws_route53_zone" "this" {
  name = var.dns_zone
}

# Fails rather than replacing a record that already exists
resource "aws_route53_record" "ui" {
  zone_id = data.aws_route53_zone.this.zone_id
  name    = var.ui_host
  type    = "A"
  ttl     = 300
  records = [var.ingress_ip]
}

# Where pull requests can be tried. Must match infra/k3s/app/sandbox.yaml
resource "aws_route53_record" "sandbox" {
  for_each = toset(["sandbox-1", "sandbox-2", "sandbox-3"])

  zone_id = data.aws_route53_zone.this.zone_id
  name    = "${each.key}.${var.dns_zone}"
  type    = "A"
  ttl     = 300
  records = [var.ingress_ip]
}
