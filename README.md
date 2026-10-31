# AEGIS NEXUS

AEGIS NEXUS is an On-Premises platform for modelling and evaluating
cascading cyber risks in the synthetic digital infrastructure of a
financial organization.

## Current status

- Documentation status: IN REVIEW
- Implementation status: Demo MVP+ working baseline
- Deployment: one isolated local instance per organization
- Database: PostgreSQL 17
- Backend: Python and FastAPI
- Simulation: NetworkX and NumPy
- CyberRisk AI: local scikit-learn model
- Infrastructure: Docker Compose

The project does not perform real cyberattacks, does not modify customer
infrastructure and is not claimed to be production-ready or regulator-certified.

## Implemented database migrations

- `0001`: organization, users, RBAC storage, infrastructure models,
  components, dependencies, provenance, imports and audit.
- `0002`: scenarios, recovery, controls, simulation runs, traces,
  results and result publication.

## Security

Secrets, environment files, database contents, imports, exports,
ML artifacts and backups must not be committed to Git.
