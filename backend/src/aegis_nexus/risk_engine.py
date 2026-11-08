from __future__ import annotations

from decimal import Decimal


RISK_METHOD_VERSION = "RISK-MATRIX-5X5-1.0"


def risk_score(likelihood: int, impact: int) -> int:
    if not 1 <= likelihood <= 5:
        raise ValueError("likelihood must be between 1 and 5")
    if not 1 <= impact <= 5:
        raise ValueError("impact must be between 1 and 5")
    return likelihood * impact


def risk_band(score: int | Decimal) -> str:
    value = int(score)
    if not 1 <= value <= 25:
        raise ValueError("risk score must be between 1 and 25")
    if value <= 4:
        return "low"
    if value <= 9:
        return "medium"
    if value <= 16:
        return "high"
    return "critical"


def validate_residual(
    *,
    inherent_likelihood: int,
    inherent_impact: int,
    residual_likelihood: int | None,
    residual_impact: int | None,
) -> tuple[int, int, int] | None:
    if (residual_likelihood is None) != (residual_impact is None):
        raise ValueError("residual likelihood and impact must be supplied together")
    if residual_likelihood is None or residual_impact is None:
        return None
    inherent = risk_score(inherent_likelihood, inherent_impact)
    residual = risk_score(residual_likelihood, residual_impact)
    if residual > inherent:
        raise ValueError("residual risk cannot exceed inherent risk")
    return residual_likelihood, residual_impact, residual

