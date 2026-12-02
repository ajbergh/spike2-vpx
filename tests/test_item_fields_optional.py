"""item_fields: a name starting "?" is optional (a mod of the table may have removed that object)."""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools", "spike2_emu", "vpx"))
import vpxshadow  # noqa: E402


class _Table:
    """Just enough of vpxfile.VpxTable for item_fields: no objects at all."""
    items = []

    def item_info(self, data):  # pragma: no cover - never called with no items
        raise AssertionError("no items")


def test_missing_optional_object_is_skipped():
    m = {"item_fields": {"?zCol_Rubber_Sleeve010": {"CLDR": 0}}}
    assert vpxshadow.item_fields(_Table(), m) == {}


def test_missing_required_object_still_fails():
    m = {"item_fields": {"zCol_Rubber_Sleeve010": {"CLDR": 0}}}
    with pytest.raises(KeyError, match="zcol_rubber_sleeve010"):
        vpxshadow.item_fields(_Table(), m)
