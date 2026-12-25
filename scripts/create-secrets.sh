#!/usr/bin/env bash
# Generates the secrets of this cluster. They only exist inside it and die with it.
source "$(dirname "$0")/lib.sh"

random() { openssl rand -hex "$1"; }

if ! kubectl --namespace shop get secret postgres >/dev/null 2>&1; then
  app_password="$(random 24)"
  metrics_token="$(random 24)"

  # From stdin: arguments are visible to every process of the machine.
  kubectl apply -f - <<YAML
apiVersion: v1
kind: Secret
metadata: { name: postgres, namespace: shop }
stringData:
  superuser-password: "$(random 24)"
  app-password: "$app_password"
---
apiVersion: v1
kind: Secret
metadata: { name: shop, namespace: shop }
stringData:
  DATABASE_URL: "postgresql://shop:$app_password@postgres.shop.svc.cluster.local:5432/shop"
  SECRET_KEY: "$(random 40)"
  METRICS_TOKEN: "$metrics_token"
---
apiVersion: v1
kind: Secret
metadata: { name: scrape-tokens, namespace: observability }
stringData:
  shop-metrics-token: "$metrics_token"
YAML
fi

tls="$local_dir/tls"
mkdir -p "$tls"
if [[ ! -f $tls/tls.crt ]]; then
  umask 077
  openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -nodes -days 30 \
    -subj "/CN=ross_infra local CA" -addext keyUsage=critical,keyCertSign,cRLSign \
    -keyout "$tls/ca.key" -out "$tls/ca.crt" 2>/dev/null
  openssl req -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -nodes \
    -subj "/CN=$host" -keyout "$tls/tls.key" -out "$tls/tls.csr" 2>/dev/null
  openssl x509 -req -in "$tls/tls.csr" -CA "$tls/ca.crt" -CAkey "$tls/ca.key" -days 30 \
    -extfile <(printf '%s\n' "subjectAltName=DNS:$host" extendedKeyUsage=serverAuth \
      basicConstraints=CA:FALSE authorityKeyIdentifier=keyid) \
    -out "$tls/tls.crt" 2>/dev/null
  # The authority is only needed once. Without its key nobody can sign another certificate.
  rm "$tls/ca.key" "$tls/tls.csr"
fi
kubectl --namespace shop create secret tls shop-tls --cert="$tls/tls.crt" --key="$tls/tls.key" \
  --dry-run=client -o yaml | kubectl apply -f -
