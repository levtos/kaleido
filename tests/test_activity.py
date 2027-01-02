from kaleido.core.dashboard import changes


def test_only_confirmed_changes_from_the_current_catalog():
    def row(index, message):
        return {
            "at": "2027-01-01T10:00:00Z",
            "id": index,
            "reasons": [{"rule_id": "lighting", "message": message}],
            "color": index,
        }

    rows = [row(4, "Abend"), row(3, "Abend"), row(2, "Tag"), row(1, "Tag")]
    catalog = {"lighting": ("Tag", "Abend")}
    assert changes(rows, catalog) == [
        {"at": rows[2]["at"], "id": "3-0", "label": "Abend"}
    ]
    assert not changes([row(3, "private"), *rows[2:]], catalog)
    assert not changes([row(3, "Abend"), {}, row(1, "Tag")], catalog)
