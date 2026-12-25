#!/usr/bin/env bash
# Runs the real provider against a read-only fake API, from saved records to an imported state.
# Usage: import.sh [zone.json zone_id zone_name]
set -euo pipefail

root="$(cd "$(dirname "$0")/../.." && pwd)"
zone_file="$(realpath "${1:-$root/cloudflare/tests/fixtures/zone.json}")"
zone_id="${2:-00000000000000000000000000000000}"
zone_name="${3:-example.com}"
port="${FAKE_API_PORT:-18790}"

work="$(mktemp -d)"
trap 'kill "${api:-}" 2>/dev/null || true; rm -rf "$work"' EXIT
cp "$root"/cloudflare/*.tf "$root"/cloudflare/*.tofu "$root/cloudflare/.terraform.lock.hcl" "$work"
[[ -d "$root/cloudflare/.terraform" ]] && cp -R "$root/cloudflare/.terraform" "$work"
rm -f "$work"/*_override.tf

"$root/scripts/records-to-tfvars.py" "$zone_id" "$zone_name" <"$zone_file" >"$work/zone.auto.tfvars.json"
python3 "$root/cloudflare/tests/fake_api.py" "$zone_file" "$port" "$work/requests.log" &
api=$!

# Whatever is in the environment, the provider only gets this address and a token of zeros.
unset "${!CLOUDFLARE_@}"
export CLOUDFLARE_BASE_URL="http://127.0.0.1:$port/client/v4"
export CLOUDFLARE_API_TOKEN="0000000000000000000000000000000000000000"
export TF_VAR_state_passphrase="only-for-tests-0000"
export TF_VAR_settings='{"min_tls_version":"1.2"}'
cd "$work"

fail() { echo "FAIL: $1" >&2; exit 1; }
plan() { tofu plan -input=false -no-color -out=plan.tfplan "$@" >plan.txt 2>&1; }
guard() { tofu show -json plan.tfplan | "$root/scripts/plan-guard.py" "$@"; }

tofu init -input=false >/dev/null
expected=$(($(grep -c '"id"' zone.auto.tfvars.json) + 1))

plan || { cat plan.txt; fail "the import plan does not work"; }
echo "first plan: $(guard --import-only)"
[[ "$(guard)" == "import=$expected create=0 update=0"* ]] || fail "expected $expected imports"

tofu apply -input=false plan.tfplan >/dev/null
grep -qv '^GET ' requests.log && fail "the import tried to write"
echo "imported $(tofu state list | wc -l) resources with $(wc -l <requests.log) GET requests and no writes"

grep -q '"encrypted_data"' terraform.tfstate || fail "the state is not encrypted"
grep -q "$zone_name" terraform.tfstate && fail "the state shows its contents"
echo "the state is encrypted"

plan -detailed-exitcode || fail "the plan after the import is not empty"
echo "second plan: no changes"

python3 - <<'PY'
import json
path = "zone.auto.tfvars.json"
data = json.load(open(path))
key = next(iter(data["records"]))
data["records"][key]["comment"] = "changed outside a review"
json.dump(data, open(path, "w"))
PY
plan
guard --import-only >/dev/null 2>&1 && fail "the guard let a change through the first import"
echo "a changed record is stopped by --import-only"

python3 - <<'PY'
import json
path = "zone.auto.tfvars.json"
data = json.load(open(path))
data["records"].pop(next(iter(data["records"])))
json.dump(data, open(path, "w"))
PY
plan && fail "a removed record was planned for deletion"
grep -q "prevent_destroy" plan.txt || { cat plan.txt; fail "the plan failed for another reason"; }
echo "a removed record is stopped by prevent_destroy"
