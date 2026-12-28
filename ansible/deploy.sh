#!/usr/bin/env bash
# Run the redos-agent playbook using credentials/gateway settings from .env.
# Extra arguments are passed through to ansible-playbook (e.g. --limit HOST).
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ENV_FILE="${ENV_FILE:-$ROOT/.env}"
if [[ -f "$ENV_FILE" ]]; then
  set -a
  # shellcheck disable=SC1090
  source "$ENV_FILE"
  set +a
fi

if [[ -z "${REDOS_SSH_USER:-}" ]]; then
  REDOS_SSH_USER=root
fi
if [[ -z "${REDOS_SSH_PASSWORD:-}" ]]; then
  echo "error: REDOS_SSH_PASSWORD is not set (put it in $ENV_FILE)" >&2
  exit 2
fi
if ! command -v sshpass >/dev/null 2>&1; then
  echo "error: sshpass is required for password SSH auth; install it (e.g. sudo pacman -S sshpass)" >&2
  exit 2
fi

VARS_FILE="$(mktemp)"
chmod 600 "$VARS_FILE"
cleanup() { rm -f "$VARS_FILE"; }
trap cleanup EXIT

export ROOT REDOS_SSH_USER VARS_FILE
python3 - <<'PY'
import json, os
vars_map = {
    "ansible_user": os.environ["REDOS_SSH_USER"],
    "ansible_password": os.environ["REDOS_SSH_PASSWORD"],
}
mapping = {
    "REDOS_GATEWAY_URL": "gateway_url",
    "REDOS_GATEWAY_HOST": "gateway_host",
    "REDOS_GATEWAY_HOST_IP": "gateway_host_ip",
    "REDOS_AGENT_TOKEN": "agent_token",
    "REDOS_SSH_COMMON_ARGS": "ansible_ssh_common_args",
}
for env_key, var in mapping.items():
    if os.environ.get(env_key):
        vars_map[var] = os.environ[env_key]
vars_map.setdefault(
        "ansible_ssh_common_args",
        "-o ConnectTimeout=5 -o ConnectionAttempts=1 "
        "-o GSSAPIAuthentication=no -o PreferredAuthentications=password,publickey",
    )
with open(os.environ["VARS_FILE"], "w") as f:
    json.dump(vars_map, f)
PY

INVENTORY="${REDOS_INVENTORY:-$ROOT/ansible/inventory.py}"
export ANSIBLE_HOST_KEY_CHECKING="${ANSIBLE_HOST_KEY_CHECKING:-False}"
ansible-playbook -i "$INVENTORY" "$ROOT/ansible/deploy-agent.yml" --forks "${REDOS_FORKS:-20}" -e @"$VARS_FILE" "$@"
