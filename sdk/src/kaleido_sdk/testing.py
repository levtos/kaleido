from . import FieldValue, JsonValue


def published(value: JsonValue) -> FieldValue:
    return FieldValue(value=value, status="valid", quality="healthy")
