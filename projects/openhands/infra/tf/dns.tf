data "aws_route53_zone" "this" {
  name = var.dns_zone
}

# Fails rather than replacing a record that already exists
resource "aws_route53_record" "ui" {
  zone_id = data.aws_route53_zone.this.zone_id
  name    = var.ui_host
  type    = "A"
  ttl     = 300
  records = [hcloud_server.host.ipv4_address]
}
