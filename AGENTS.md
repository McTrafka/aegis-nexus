# AGENTS.md

## Scope

These rules apply to the entire AEGIS NEXUS repository and to human or AI contributors.

## Workflow

- Never push feature work directly to `main`. Use a task branch and pull request.
- Do not commit generated backups, dumps, imports, exports, secrets, `.env` files or ML artifacts.
- Treat deployed database migrations as immutable. Add a new forward-only migration with the next unused numeric prefix.
- Keep backend OpenAPI, the frontend contract copy, generated TypeScript types and contract tests synchronized.
- Do not invent API routes or request fields. Implement only the checked-in OpenAPI contract.
- Run the relevant backend, frontend, contract and smoke tests before merge.
- Do not deploy automatically from an unreviewed pull request.

## Product boundaries

- The application is an on-premises cyber-risk modelling platform; it must not execute real attacks or modify customer infrastructure.
- Current ML is local and synthetic-only. Do not describe it as trained on real banking data or suitable for production decisions.
- External datasets require an explicit ingestion, validation, provenance, privacy and model-governance design before implementation.

## Release discipline

- A release must be reproducible from Git history plus documented secrets/configuration.
- Release installers, migrations, OpenAPI files and smoke tests belong in Git.
- After deployment, run the release smoke test, create the database/Git backup, and run restore verification.
