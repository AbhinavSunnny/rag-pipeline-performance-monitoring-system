#!/usr/bin/env bash
# Server-side Kubernetes lint using an ephemeral kind cluster.
# Validates Kustomize base and Helm-rendered production-reference manifests with
# kubectl apply --dry-run=server (API-server schema/admission validation only;
# no workloads are created). Requires kind, kubectl, helm and Docker.
set -euo pipefail

cd "$(dirname "$0")/.."
CLUSTER="rag-server-lint-$$"

for tool in kind kubectl helm docker; do
  if ! command -v "$tool" >/dev/null 2>&1; then
    echo "missing required tool: $tool" >&2
    exit 2
  fi
done

cleanup() {
  kind delete cluster --name "$CLUSTER" >/dev/null 2>&1 || true
}
trap cleanup EXIT

kind create cluster --name "$CLUSTER" --wait 120s
kubectl config use-context "kind-$CLUSTER" >/dev/null

echo "== kustomize render =="
kubectl kustomize deployment/k8s/base >/dev/null

echo "== kubectl server-side dry-run: kustomize base =="
kubectl apply --dry-run=server --validate=strict -k deployment/k8s/base

echo "== helm lint =="
helm lint deployment/k8s/helm/rag-platform

echo "== helm template server-side dry-run =="
helm template rag-platform deployment/k8s/helm/rag-platform \
  | kubectl apply --dry-run=server --validate=strict -f -

echo "server-side kubectl/helm lint passed"
