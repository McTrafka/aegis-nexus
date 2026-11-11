"""Administrative revocation of an external feature mapping (V14.6a).

Separate procedure, deliberately not exposed through the HTTP API. The actor
must hold ``ml_external_mapping:revoke`` (checked with the application RBAC
matrix); migration 0009's ``ml_feature_mapping_revoke`` repeats the check,
performs the transition and writes the audit event in the same transaction.

Usage (inside the API container)::

    python -m aegis_nexus.cli.revoke_feature_mapping --mapping-id <uuid> --actor <username>

The reason (10-2000 characters) is read from standard input so it does not
appear in the process list or shell history. It is stored on the mapping and
never written to the audit event.
"""

from __future__ import annotations

import argparse
import sys
from uuid import UUID, uuid4

from sqlalchemy import text

from aegis_nexus.database import get_engine
from aegis_nexus.permissions import Permission, Role, has_permission


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Revoke an approved or submitted external feature mapping")
    parser.add_argument("--mapping-id", required=True, type=UUID)
    parser.add_argument("--actor", required=True, help="username of the revoking administrator")
    args = parser.parse_args(argv)
    reason = sys.stdin.read().strip()
    if not 10 <= len(reason) <= 2000:
        print("FAIL: the reason must contain 10-2000 characters (read from standard input)", file=sys.stderr)
        return 2
    with get_engine().begin() as connection:
        actor = connection.execute(
            text(
                """
                SELECT u.id, array_agg(r.role::text) AS roles
                  FROM app_user u
                  JOIN user_role r ON r.user_id = u.id
                  JOIN ml_feature_mapping m ON m.organization_id = u.organization_id AND m.id = :mapping_id
                 WHERE u.username = :username AND u.status = 'active'
                 GROUP BY u.id
                """
            ),
            {"mapping_id": args.mapping_id, "username": args.actor},
        ).mappings().one_or_none()
        if actor is None:
            print("FAIL: mapping or active actor not found in the same organization", file=sys.stderr)
            return 1
        if not has_permission({Role(role) for role in actor["roles"]}, Permission.ML_EXTERNAL_MAPPING_REVOKE):
            print("FAIL: the actor lacks ml_external_mapping:revoke", file=sys.stderr)
            return 1
        connection.execute(
            text("SELECT ml_feature_mapping_revoke(:mapping_id, :actor, :reason, :correlation)"),
            {"mapping_id": args.mapping_id, "actor": actor["id"], "reason": reason,
             "correlation": f"cli-revoke-{uuid4()}"},
        )
    print(f"REVOKED {args.mapping_id}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
