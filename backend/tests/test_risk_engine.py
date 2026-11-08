import pytest

from aegis_nexus.risk_engine import risk_band, risk_score, validate_residual


@pytest.mark.parametrize(
    ("score", "expected"),
    [(1, "low"), (4, "low"), (5, "medium"), (9, "medium"),
     (10, "high"), (16, "high"), (17, "critical"), (25, "critical")],
)
def test_risk_band_boundaries(score: int, expected: str) -> None:
    assert risk_band(score) == expected


def test_risk_score_is_five_by_five_matrix() -> None:
    assert risk_score(4, 5) == 20
    with pytest.raises(ValueError):
        risk_score(0, 5)
    with pytest.raises(ValueError):
        risk_score(4, 6)


def test_residual_risk_must_be_complete_and_not_exceed_inherent() -> None:
    assert validate_residual(
        inherent_likelihood=5,
        inherent_impact=4,
        residual_likelihood=2,
        residual_impact=3,
    ) == (2, 3, 6)

    with pytest.raises(ValueError, match="supplied together"):
        validate_residual(
            inherent_likelihood=5,
            inherent_impact=4,
            residual_likelihood=2,
            residual_impact=None,
        )
    with pytest.raises(ValueError, match="cannot exceed"):
        validate_residual(
            inherent_likelihood=2,
            inherent_impact=2,
            residual_likelihood=3,
            residual_impact=2,
        )
