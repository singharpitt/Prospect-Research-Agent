#!/usr/bin/env bash
# Writes .env.production: asks for the address, email and password, and makes
# every other secret itself. Search and AI keys are copied from .env if present.
set -euo pipefail
cd "$(dirname "$0")/.."
out=.env.production
if [[ -e $out ]]; then
  echo "$out exists already. Move it away first if you want a new one." >&2
  exit 1
fi

read -rp "Web address, for example pra.example.com: " site
read -rp "Email you will sign in with: " email
while :; do
  read -rsp "Password, 14 characters or more: " password; echo
  if [[ ${#password} -lt 14 ]]; then echo "Too short."; continue; fi
  if [[ $password == *[\'\$\\]* ]]; then echo "Please do not use ' \$ or \\ in it."; continue; fi
  read -rsp "The same password again: " again; echo
  [[ $password == "$again" ]] && break
  echo "They are different. Try again."
done

key() { { grep -E "^$1=" .env 2>/dev/null || true; } | tail -n1 | cut -d= -f2-; }
umask 077
cat > "$out" <<EOF
SITE_ADDRESS=$site
CORS_ORIGINS=https://$site
OPERATOR_EMAIL=$email
OPERATOR_PASSWORD='$password'
SESSION_SECRET=$(openssl rand -hex 32)
API_TOKEN=$(openssl rand -hex 32)
POSTGRES_USER=pra
POSTGRES_PASSWORD=$(openssl rand -hex 24)
POSTGRES_DB=pra
SEARCH_PROVIDER=$(key SEARCH_PROVIDER)
SEARCH_API_KEY=$(key SEARCH_API_KEY)
AI_PROVIDER=$(key AI_PROVIDER)
AI_API_KEY=$(key AI_API_KEY)
EOF
echo "Saved $out. Keep it private and never commit it."
