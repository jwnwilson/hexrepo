#!/bin/bash
# Prints the address of the tunnel's server that Terraform made. Only for setting
# up the tunnel: DNS uses tunnel-address.sh, which needs a tunnel that works.
set -euo pipefail

cd "$(dirname "$0")/.."
creds=$(aws configure export-credentials --format env) ||
  { echo "Sign in to AWS first: aws login" >&2; exit 1; }
eval "$creds"
terraform -chdir=infra/tf/edge init -input=false > /dev/null
address=$(terraform -chdir=infra/tf/edge output -raw address)
# When it has made nothing, Terraform doesn't fail: it prints nothing, or a warning
[[ $address =~ ^([0-9]{1,3}\.){3}[0-9]{1,3}$ ]] ||
  { echo "Terraform has no server. Run make edge-apply, or add IP=<address>." >&2; exit 1; }
echo "$address"
