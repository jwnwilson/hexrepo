#!/bin/bash
# Copies Pi Roam's files, which are its sessions, settings and projects, to this
# computer, or puts such a copy back. Stops Pi Roam meanwhile, so the copy is whole.
# Sandboxes aren't in it. The copy has secrets, so keep it private.
# Usage: backup.sh save | restore <file>
set -euo pipefail

cd "$(dirname "$0")/.."
# shellcheck source=/dev/null
source scripts/target.sh
action=${1:-} file=${2:-}
folder=${BACKUPS:-$HOME/cluster-backups}/$TARGET_NAME
case "$action" in
  save) what="This stops Pi Roam on $DOMAIN while it is copied." ;;
  restore)
    # zsh and make leave the ~ of FILE=~/copy as it is
    # shellcheck disable=SC2088
    [[ $file != "~/"* ]] || file=$HOME/${file#*/}
    # Reads all of it, and looks for the folder that only Pi Roam's files have
    if [[ ! -s $file ]] || ! listed=$(tar -tzf "$file") || ! grep -qx '\./home/' <<< "$listed"; then
      echo "That isn't a whole backup of Pi Roam: make restore FILE=..." >&2
      exit 1
    fi
    what="This replaces every session and setting of Pi Roam on $DOMAIN with $file." ;;
  *) echo "Usage: backup.sh save | restore <file>" >&2; exit 2 ;;
esac

roam() { kubectl -n pi-roam "$@"; }
if ! kubectl get node "$AGENT_NODE" > /dev/null; then
  echo "kubectl must reach the cluster that has $AGENT_NODE." >&2
  exit 1
fi
image=$(roam get statefulset roam -o jsonpath='{.spec.template.spec.containers[?(@.name=="roam")].image}')
[[ -n $image ]] || { echo "Pi Roam isn't installed there." >&2; exit 1; }
confirm "$what" || exit 1

finish() {
  local code=$?
  roam delete pod backup --ignore-not-found --grace-period=1 > /dev/null || true
  if ! roam scale statefulset roam --replicas=1 > /dev/null; then
    echo "Pi Roam is still stopped. Run make deploy in pi_roam." >&2
    code=1
  fi
  exit "$code"
}
trap finish EXIT
roam scale statefulset roam --replicas=0 > /dev/null
roam wait pod roam-0 --for=delete --timeout=5m > /dev/null
# As root, because some files belong to Docker's users. It can't reach any network:
# the namespace's rules give it none
roam apply -f - > /dev/null << YAML
apiVersion: v1
kind: Pod
metadata: {name: backup}
spec:
  restartPolicy: Never
  automountServiceAccountToken: false
  enableServiceLinks: false
  nodeSelector: {kubernetes.io/hostname: $AGENT_NODE}
  tolerations: [{operator: Exists}]
  containers:
    - name: backup
      image: $image
      command: [sleep, "86400"]
      securityContext: {runAsUser: 0, allowPrivilegeEscalation: false}
      volumeMounts: [{name: state, mountPath: /state}]
  volumes:
    - name: state
      persistentVolumeClaim: {claimName: state-roam-0}
YAML
roam wait pod backup --for=condition=Ready --timeout=5m > /dev/null

if [[ $action == save ]]; then
  umask 077
  mkdir -p "$folder"
  file=$folder/$(date +%Y-%m-%d-%H%M%S).tar.gz
  # Only a whole one gets its name
  roam exec backup -- tar -C /state --numeric-owner --exclude=./.restoring -czf - . > "$file.part"
  gzip -t "$file.part"
  mv "$file.part" "$file"
  echo "Saved $file"
else
  # Beside what is there, which only goes once all of the copy has arrived
  roam exec backup -- sh -c 'rm -rf /state/.restoring && mkdir /state/.restoring'
  roam exec -i backup -- tar -C /state/.restoring --numeric-owner -xzpf - < "$file"
  roam exec backup -- sh -euc '
    cd /state
    find . -mindepth 1 -maxdepth 1 ! -name .restoring -exec rm -rf {} +
    find .restoring -mindepth 1 -maxdepth 1 -exec mv {} . \;
    chown --reference=.restoring . && chmod --reference=.restoring .
    rmdir .restoring'
  echo "Put back $file"
fi
