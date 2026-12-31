# Where the sandboxes show their work: see infra/app/preview.yaml. All five, because
# a name without a sandbox does no harm. OpenHands has sandbox-1 to sandbox-3.
# Fails rather than replacing a record that already exists
resource "aws_route53_record" "preview" {
  for_each = toset([for number in range(1, 6) : "sandbox-pi-${number}"])

  zone_id = data.aws_route53_zone.this.zone_id
  name    = "${each.key}.${var.dns_zone}"
  type    = "A"
  ttl     = 300
  records = [var.ingress_ip]
}
