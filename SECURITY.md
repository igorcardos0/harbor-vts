# Security

## Reporting a problem

Open a private security advisory on GitHub (Security tab of this repository) or contact the maintainer through the GitHub profile. Please do not open a public issue for a vulnerability.

## What this project does

- Passwords are hashed with argon2; login answers are the same for unknown e-mail and wrong password.
- Access tokens are short-lived JWTs; roles (viewer, operator, admin) are enforced on the server, never only in the UI.
- Login and guest endpoints are rate limited per address.
- CORS accepts only the configured origins.
- Containers run as a non-root user and only the reverse proxy publishes ports.
- Secrets live in `.env`, which is git-ignored.

## Known limits

Tokens cannot be revoked before they expire, and rate limits are per instance. See [ADR 0007](docs/adr/0007-auth-jwt-sem-estado.md) for the trade-offs. This is a portfolio project: the traffic is simulated and the system is not certified for real navigation or port operations.
