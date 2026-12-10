# Contributing

Issues and suggestions are welcome. To work on the code:

```bash
cp .env.example .env
uv sync --all-packages
make up migrate seed       # Kafka + PostGIS, schema, dev users
make lint test             # must pass before a commit
```

- Commits follow [Conventional Commits](https://www.conventionalcommits.org) in English (`feat(api): ...`, `fix(web): ...`), one logical step each.
- Event contracts live in `packages/contracts`; change both producer and consumer in the same commit, and bump the topic version for a breaking change.
- Every consumer must be idempotent. Tests never depend on a live AIS source: use the simulator.
- A stack change needs an ADR in `docs/adr/`.
