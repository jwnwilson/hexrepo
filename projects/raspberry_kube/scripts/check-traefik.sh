#!/bin/bash
# Asks every site for the same page through ingress-nginx and Traefik, and shows
# any difference. Changes nothing, and works whichever one visitors use.
set -euo pipefail

work=$(mktemp -d)
# shellcheck disable=SC2329 # The trap runs it
cleanup() {
  # shellcheck disable=SC2046 # One argument for each job
  kill $(jobs -p) 2> /dev/null || true
  wait 2> /dev/null || true
  rm -rf "$work"
}
trap cleanup EXIT

forward() { # namespace, service, file for the ports
  kubectl port-forward -n "$1" "service/$2" :80 :443 > "$3" 2>&1 &
  for _ in {1..20}; do
    [[ $(grep -c '^Forwarding from 127' "$3") == 2 ]] && return
    sleep 1
  done
  cat "$3" >&2
  exit 1
}
port() { sed -n "s/^Forwarding from 127.0.0.1:\([0-9]*\) -> $2\$/\1/p" "$1"; }

forward default ingress-nginx-controller "$work/nginx"
forward traefik traefik "$work/traefik"
nginx="$(port "$work/nginx" 80) $(port "$work/nginx" 443)"
traefik="$(port "$work/traefik" 8000) $(port "$work/traefik" 8443)"

# Leaves out what differs without mattering: random values in login links, and the
# type and last slash of a redirect
answer() { # site, address, HTTP port, HTTPS port
  curl -sk -m 20 -o /dev/null --connect-to "$1:80:127.0.0.1:$3" --connect-to "$1:443:127.0.0.1:$4" \
    -w '%{http_code} type=%{content_type} to=%header{location} hsts=%header{strict-transport-security}\n' "$2" |
    sed -E -e 's/(state|nonce|code_challenge)=[^& ]*/\1=.../g' \
      -e 's/^(30[0-9]) type=[^ ]*/\1/' -e 's#to=(https?://[^/ ]*)/ #to=\1 #' || echo "no answer"
}
certificate() { # site, HTTPS port
  local found
  found=$(openssl s_client -connect "127.0.0.1:$2" -servername "$1" < /dev/null 2> /dev/null |
    openssl x509 -noout -subject -fingerprint -sha256 2> /dev/null) || found="no certificate"
  case "$found" in
    *"Fake Certificate"* | *"TRAEFIK DEFAULT CERT"*) echo "only a placeholder certificate" ;;
    *) echo "$found" ;;
  esac
}
answers() { # site, HTTP port, HTTPS port
  echo "http  $(answer "$1" "http://$1/" "$2" "$3")"
  echo "https $(answer "$1" "https://$1/" "$2" "$3")"
  certificate "$1" "$3"
}

sites=$(kubectl get ingress -A -o jsonpath='{range .items[*].spec.rules[*]}{.host}{"\n"}{end}' | sort -u)
[[ -n $sites ]] || { echo "Found no sites." >&2; exit 1; }
different=0
for site in $sites; do
  # shellcheck disable=SC2086 # Two ports each
  if changes=$(diff <(answers "$site" $nginx) <(answers "$site" $traefik)); then
    echo "ok    $site"
  else
    different=$((different + 1))
    printf 'DIFF  %s (< ingress-nginx, > Traefik)\n%s\n' "$site" "$changes"
  fi
done
exit "$((different > 0))"
