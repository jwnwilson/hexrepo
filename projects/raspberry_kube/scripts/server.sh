#!/bin/bash
# Makes the target's server, then writes its address and the list of machines for the
# next steps. What differs between providers ends here.
set -euo pipefail

cd "$(dirname "$0")/.."
# shellcheck source=/dev/null
source scripts/target.sh
./scripts/terraform.sh server apply
key=$(./scripts/ssh-key.sh private-file)
umask 077
./scripts/terraform.sh server output | python3 -c '
import ipaddress, json, pathlib, re, sys

folder, node, key = pathlib.Path(sys.argv[1]), sys.argv[2], sys.argv[3]
sign_in = f"\n          ansible_ssh_private_key_file: {json.dumps(key)}" if key else ""
found = {name: one["value"] for name, one in json.load(sys.stdin).items()}
address = ipaddress.IPv4Address(found["address"])
blocked = " ".join(str(ipaddress.IPv4Address(one)) for one in found["blocked_addresses"])
user = found["ssh_user"]
if not re.fullmatch("[a-z][a-z0-9-]*", user):
    sys.exit("The server has an unusable ssh_user.")
warning = "# Written by make up, from what Terraform made. Changes here are lost\n"
(folder / "server.env").write_text(
    f"{warning}ADDRESS={address}\nPROVIDER_ADDRESSES=\"{blocked}\"\n"
)
(folder / "inventory.yaml").write_text(
    f"""{warning}cluster:
  vars:
    ansible_user: {user}
  children:
    control_plane:
      hosts:
        {node}:
          ansible_host: {address}{sign_in}
    workers:
      hosts: {{}}
"""
)
' "$TARGET_FOLDER" "$AGENT_NODE" "$key"
