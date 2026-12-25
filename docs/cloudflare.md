# Cloudflare as code

`cloudflare/` describes the DNS records and a few low-risk settings of one zone. It was written for a zone that already exists and serves live sites, so the first goal is to take control of it **without changing anything**.

## Why OpenTofu

The HCL runs on both [OpenTofu](https://opentofu.org) 1.13 and Terraform 1.17, and CI tests it with both. OpenTofu is the one used, for two reasons:

- It encrypts the state and saved plans before writing them. The state of this module holds every record of the zone.
- It is open source (MPL 2.0). Terraform has used the Business Source License since 1.6. That license allows this use, so it is a preference and not a need.

The encryption is in `encryption.tofu`, a file Terraform ignores. The consequence is that a state written here can only be read by OpenTofu.

## What protects the zone

| Risk | Protection |
| --- | --- |
| The first import also changes a record | `plan-guard.py --import-only` fails if the plan has anything but imports |
| A record is deleted by removing it from the variables | `prevent_destroy`: the plan fails |
| A change replaces a record, with a gap in between | `prevent_destroy` and the guard, which always rejects replacements |
| A tunnel loses its proxy, or a CNAME collides with another record | Variable validation, before any request |
| An address becomes public by accident | A `check` warns, unless the record is listed in `dns_only_addresses` |
| A risky setting is added in passing | Only the settings on a short list are accepted |
| CI shows private hostnames | The plan goes to a file and only the number of changes is printed |
| CI applies something | There is no apply step, and its token can only read |

`prevent_destroy` does not protect against deleting the whole resource block from the code, or against changes made in the Cloudflare dashboard. The next plan shows those.

## Real import, rehearsed

`cloudflare/tests/import.sh` runs the real provider against a small fake API that serves a saved zone and refuses every write. It imports, checks that the log has only `GET` requests, checks that the state is encrypted, plans again and expects no changes, and then tries a change and a deletion to see them stopped.

The script drops any `CLOUDFLARE_*` variable it inherits and points the provider at `127.0.0.1`. It also passes inside a network namespace that has only a loopback interface (`unshare -rn`, with the provider already downloaded), so nothing in it depends on or reaches the real API.

The fake API answers with the shape of the real one, but it is not the real one. The first plan against Cloudflare can still show differences, for example in fields with a default.

## First plan against the real zone

1. In the Cloudflare dashboard, **My Profile > API Tokens > Create Token > Custom token**:
   - Permissions: **Zone / DNS / Read**. Add **Zone / Zone Settings / Read** only if you fill in `settings`.
   - Zone resources: **Include / Specific zone /** your zone.
   - An expiry date.

   Nothing else. With this token an apply cannot change the zone even by mistake: Cloudflare refuses the write.

2. Generate the private variables from what exists. `ZONE_ID` is on the overview page of the zone.

   ```bash
   read -rs CLOUDFLARE_API_TOKEN && export CLOUDFLARE_API_TOKEN
   curl -s -H "Authorization: Bearer $CLOUDFLARE_API_TOKEN" \
     "https://api.cloudflare.com/client/v4/zones/$ZONE_ID/dns_records?per_page=5000" |
     scripts/records-to-tfvars.py "$ZONE_ID" example.com > cloudflare/private.auto.tfvars.json
   ```

3. Plan. Keep the passphrase in a password manager: without it the state cannot be read.

   ```bash
   read -rs TF_VAR_state_passphrase && export TF_VAR_state_passphrase
   cd cloudflare
   tofu init
   tofu plan -out=plan.tfplan
   tofu show -json plan.tfplan | ../scripts/plan-guard.py --import-only
   ```

   The expected answer is `import=N create=0 update=0 replace=0 delete=0`, with N equal to the number of records.

4. Apply that saved plan. An import only writes the state, so the read-only token is enough.

A token that can write is only needed for the first real change, and belongs on the machine that applies, not in CI.

## State

The state starts as a local encrypted file. That is enough for one person on one machine and has two problems: a lost disk loses it, and CI cannot see it. While CI has no state, it plans the import again on every pull request, which still detects any difference with the live zone.

The next step is a **private R2 bucket**, through the S3 backend:

- It costs nothing at this size and needs no new provider.
- `use_lockfile = true` creates the lock with a conditional write (`If-None-Match: *`), which R2 evaluates atomically. Two applies at the same time cannot both get it, and no DynamoDB table is needed.
- Cloudflare encrypts the bucket at rest, but whoever has the key of the bucket reads the file. The encryption of OpenTofu covers that case.
- CI gets a key that only reads, so it cannot take the lock: it plans with `-lock=false`.
- The bucket must be created by hand. Managing the bucket that stores the state with that same state is a loop.
- R2 has no object versioning, so keep a copy before a risky change: `tofu state pull > backup`. That output is not encrypted.

To use it, copy `backend_override.tf.example` to `backend_override.tf`, fill it in, and run `tofu init -migrate-state`.

## CI

The `Cloudflare plan` workflow needs an environment named `cloudflare-read` with three secrets: `CLOUDFLARE_API_TOKEN` (the read-only one), `ZONE_TFVARS_JSON` (the private file) and `STATE_PASSPHRASE`. Without them it says so and ends.
