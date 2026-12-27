"""One selected sample and one index entry. No access to storage or time."""

from kaleido_sdk import DataRequest, Evaluation


def select_data(inputs, configuration, state, now, feedback):
    return DataRequest(tables={"samples": (f"item_{state.get('cursor', 0)}",)})


def evaluate(inputs, configuration, state, now, feedback):
    cursor = state.get("cursor", 0)
    key = f"item_{cursor}"
    selected = inputs.data["samples"].get(key, {"visits": 0})
    updated = {**selected, "visits": selected["visits"] + 1}
    return Evaluation(
        desired={},
        reasons=(),
        due_at=None,
        state={"cursor": (cursor + 1) % 256},
        writes={"samples": {key: updated, "marker": {"last": cursor}}},
    )
