# Security Policy

## Supported versions

flux-os is pre-1.0 (`0.x`). Security fixes are made against the latest release on `main`; older
tags are not separately maintained.

## Reporting a vulnerability

Please report security vulnerabilities privately, not in a public issue or pull request.

- Preferred: use [GitHub private vulnerability reporting](https://github.com/vbc1406/tryflux/security/advisories/new)
  for this repository.
- Alternative: email vandith@getsflux.com with a description of the issue, steps to reproduce, and
  its impact.

We aim to acknowledge new reports within 5 business days and to provide an initial assessment
(severity, whether it's accepted, and a rough timeline for a fix) within 10 business days of
acknowledgment. Coordinated disclosure timing is worked out with the reporter case by case.

## Scope

flux-os is a routing proxy with a local dashboard. It has no database or telemetry. See the Security and
Scope sections of the [README](README.md) for what it deliberately does not do.

In scope:

- Anything that tricks flux-os into doing something it doesn't document, for example request forgery,
  authentication bypass, or leaking one caller's data to another.
- The dashboard (`/dashboard`) and its API (`GET /v1/flux/status`, `GET /v1/flux/usage`,
  `POST /v1/flux/providers/{name}`), including authentication bypass, CSRF or DNS rebinding against the
  local guard, clickjacking, and cross-site scripting in the dashboard.

Not vulnerabilities: the absence of rate limiting, multi-tenant isolation or enforced spend caps. These
are known non-features. The dashboard's monthly budget is display only and stops nothing.
