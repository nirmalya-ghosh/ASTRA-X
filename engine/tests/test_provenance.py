from types import SimpleNamespace
import pytest


def test_group_overlap():
    from ml.reviewed import verify_groups

    items = [
        dict(split=s, field=str(i), dataset_id=i)
        for i, s in enumerate(("train", "test", "validation"))
    ]
    verify_groups(items)
    with pytest.raises(ValueError, match="Field overlaps"):
        verify_groups([*items, dict(split="test", field="0", dataset_id=4)])
    with pytest.raises(ValueError, match="Duplicate sequence"):
        verify_groups([*items, dict(split="test", field="other", dataset_id=1)])
