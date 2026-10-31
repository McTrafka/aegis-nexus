from decimal import Decimal
from uuid import UUID

import pytest
from pydantic import ValidationError

from aegis_nexus.routers.infrastructure import (
    ComponentCreate,
    DependencyCreate,
    ModelCreate,
)


def test_model_and_component_contracts() -> None:
    model = ModelCreate(name="Synthetic payment model")
    component = ComponentCreate(
        external_key="payment-api-01",
        name="Payment API",
        component_type="application",
        criticality="critical",
        capacity=Decimal("100"),
    )
    assert model.description is None
    assert component.external_key == "payment-api-01"


def test_invalid_external_key_is_rejected() -> None:
    with pytest.raises(ValidationError):
        ComponentCreate(
            external_key="invalid key",
            name="Invalid",
            component_type="application",
            criticality="low",
        )


def test_dependency_probability_fields_are_separate() -> None:
    dependency = DependencyCreate(
        provider_id=UUID(int=1),
        dependent_id=UUID(int=2),
        dependency_type="hard",
        weight=Decimal("0.8"),
        propagation_probability=Decimal("0.25"),
        delay_steps=2,
    )
    assert dependency.weight == Decimal("0.8")
    assert dependency.propagation_probability == Decimal("0.25")


def test_out_of_range_dependency_values_are_rejected() -> None:
    with pytest.raises(ValidationError):
        DependencyCreate(
            provider_id=UUID(int=1),
            dependent_id=UUID(int=2),
            dependency_type="hard",
            weight=Decimal("1.1"),
            propagation_probability=Decimal("0.25"),
            delay_steps=2,
        )
