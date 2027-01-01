import pytest

from kaleido_sdk import (
    DashboardElement,
    DashboardReading,
    Evaluation,
    Manifest,
    validate_result,
)


def test_module_may_offer_dashboard_values_it_declared():
    manifest = Manifest(
        id="sample",
        version="0.1.0",
        sdk_version="0.8.0",
        producer_id="fixture.sample",
        entrypoint="sample:evaluate",
        resources={},
        config_schema={},
        config_revision=1,
        legacy="",
        storage_revision=1,
        dashboard={
            "progress": DashboardElement(label="Fortschritt", display="progress")
        },
    )
    result = Evaluation(
        desired={},
        reasons=(),
        due_at=None,
        state={},
        dashboard={
            "progress": DashboardReading(headline="Kalibrierung läuft", progress=50)
        },
    )
    validate_result(manifest, {}, None, result)
    with pytest.raises(ValueError, match="Invalid dashboard reading"):
        validate_result(manifest.model_copy(update={"dashboard": {}}), {}, None, result)
