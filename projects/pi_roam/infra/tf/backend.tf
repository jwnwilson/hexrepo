# Pi Roam's own. Sharing it would make each project delete the other's records.
terraform {
  backend "s3" {
    region = "eu-west-1"
    bucket = "hexrepo-jwn"
    key    = "pi_roam-dns.tfstate"
  }
}
