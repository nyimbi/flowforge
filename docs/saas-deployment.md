# Deployment path (P6)

FlowForge ships self-hostable deployment assets. It is a framework, not a
vendor-operated control plane.

## Quickstart

```bash
export FLOWFORGE_SIGNING_SECRET="$(python3 -c 'import secrets; print(secrets.token_hex(32))')"
export FLOWFORGE_APP_MODULE=my_host.app:app
cd deploy/docker && docker compose up --build
```

The Compose stack provides PostgreSQL 16, Redis 7 and the API service.
The host supplies its own FastAPI app module (which mounts FlowForge
routers and wires ports); `FLOWFORGE_APP_MODULE` selects it.

## Kubernetes / Helm

- `deploy/k8s/`: ConfigMap, Deployment, Service and HPA with readiness
  probes, resource requests/limits and a `flowforge-secrets` Secret.
- `deploy/helm/flowforge/`: equivalent chart with values for image,
  replica count, autoscaling and the signing-secret name.

Blue/green and canary *definition* rollouts are handled by the deployment
controller in `docs/deployments.md`; these manifests handle process
deployment. Combine them: run two replica sets and flip
`canary_percentage` to shift new instances between definition versions.

## Production checklist

1. Set a unique `FLOWFORGE_SIGNING_SECRET`; never use a default.
2. Point `FLOWFORGE_DATABASE_URL` at a database with all r1-r12 migrations
   applied (`make audit-2026` verifies the bundle).
3. Configure trusted principal/tenant resolvers and the external IdP
   (`docs/integrations-p3.md`) before exposing the dashboard.
4. Enable telemetry with explicit consent (`docs/audit/ux-excellence.md`).
5. Run `bash scripts/check_all.sh` and `make audit-2026` in CI.

## What is not provided

A managed, vendor-hosted SaaS (account provisioning, billing, hosted
control plane, SLA and on-call) requires infrastructure and credentials
that are outside this repository. The manifests above are the deployable
path a host operates; they are not a claim of a managed offering.
