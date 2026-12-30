# OpenHands's own. Sharing it would make each project delete the other's records.
terraform {
  backend "s3" {
    region = "eu-west-1"
    bucket = "hexrepo-jwn"
    key    = "openhands-k3s-dns.tfstate"
  }
}
