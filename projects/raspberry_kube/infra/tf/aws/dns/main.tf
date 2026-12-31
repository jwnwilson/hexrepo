data "aws_route53_zone" "this" {
  name = var.dns_zone
}

# Sends every name under k3s to the cluster, so a new app only needs an Ingress.
# Names outside k3s are unaffected. Fails rather than replacing a record.
resource "aws_route53_record" "apps" {
  zone_id = data.aws_route53_zone.this.zone_id
  name    = "*.k3s.${var.dns_zone}"
  type    = "A"
  ttl     = 300
  records = [var.ingress_ip]
}

# kubectl and GitHub's deploys reach the cluster through this name
resource "aws_route53_record" "rancher" {
  zone_id = data.aws_route53_zone.this.zone_id
  name    = "rancher.${var.dns_zone}"
  type    = "A"
  ttl     = 300
  records = [var.ingress_ip]
}
