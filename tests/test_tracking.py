"""Weld-identity bridge: pull-back matching and revision reconciliation."""

from pcf import MapItem, match_map_items, reconcile_welds


def _weld_row(number, x_mm, y_mm, world, page_w=431.8, map_item_id=""):
    wx, wy, wz = world
    return {
        "weld_number": str(number), "label": "SW", "joint": "BW", "nps": '2"',
        "x_mm": str(x_mm), "y_mm": str(y_mm),
        "page_width_mm": str(page_w), "page_height_mm": "279.4",
        "world_x": str(wx), "world_y": str(wy), "world_z": str(wz),
        "pipeline": "L1", "description": "", "neighbors": "",
        "map_item_id": map_item_id,
    }


# --- pull-back: match tracking map items back to CSV rows -------------------

def test_match_by_label_exact():
    # canvas width == page width -> scale 1.0, so x_mm maps straight to x_px
    rows = [_weld_row(1, 100, 50, (0, 0, 0)),
            _weld_row(2, 200, 80, (0, 60, 0))]
    items = [MapItem("id-A", "1", 100.0, 50.0),
             MapItem("id-B", "2", 200.0, 80.0)]
    result = match_map_items(rows, items, canvas_width=431.8)
    assert result.map_by_weld == {"1": "id-A", "2": "id-B"}
    assert all(m.method == "label" for m in result.matches)
    assert not result.unmatched_welds and not result.unmatched_items


def test_match_falls_back_to_position_when_relabelled():
    # the QC team renamed the welds, so labels no longer equal our ordinals;
    # the markers are still where we drew them, so position carries them
    rows = [_weld_row(1, 100, 50, (0, 0, 0)),
            _weld_row(2, 200, 80, (0, 60, 0))]
    items = [MapItem("id-A", "W-101", 101.0, 51.0),
             MapItem("id-B", "W-102", 199.0, 79.0)]
    result = match_map_items(rows, items, canvas_width=431.8)
    assert result.map_by_weld == {"1": "id-A", "2": "id-B"}
    assert all(m.method == "position" for m in result.matches)


def test_match_reports_both_sided_orphans():
    rows = [_weld_row(1, 100, 50, (0, 0, 0)),
            _weld_row(2, 999, 999, (0, 60, 0))]        # far from any item
    items = [MapItem("id-A", "1", 100.0, 50.0),
             MapItem("id-X", "field-add", 300.0, 300.0)]  # no matching row
    result = match_map_items(rows, items, canvas_width=431.8)
    assert result.map_by_weld == {"1": "id-A"}
    assert result.unmatched_welds == ["2"]
    assert result.unmatched_items == ["id-X"]


def test_scale_is_applied():
    # double the canvas width -> a row at 100 mm sits at 200 px
    rows = [_weld_row(1, 100, 50, (0, 0, 0))]
    items = [MapItem("id-A", "unlabelled", 200.0, 100.0)]
    result = match_map_items(rows, items, canvas_width=2 * 431.8)
    assert result.map_by_weld == {"1": "id-A"}
    assert result.matches[0].method == "position"


# --- revision reconciliation: carry identity by world position -------------

def test_reconcile_carries_added_and_removed():
    old = [_weld_row(1, 0, 0, (0, 0, 0), map_item_id="id-A"),
           _weld_row(2, 0, 0, (0, 60, 0), map_item_id="id-B"),
           _weld_row(3, 0, 0, (0, 120, 0), map_item_id="id-C")]
    # weld B unchanged; A moved to new ordinal 1; C removed; a new weld appears
    new = [_weld_row(1, 0, 0, (0, 0, 0)),      # same xyz as old #1
           _weld_row(2, 0, 0, (0, 60, 0)),     # same xyz as old #2
           _weld_row(3, 0, 0, (0, 200, 0))]    # brand new position
    result = reconcile_welds(old, new)
    carried = {c.new_weld_number: c.map_item_id for c in result.carried}
    assert carried == {"1": "id-A", "2": "id-B"}
    assert [a.new_weld_number for a in result.added] == ["3"]
    assert [(r.old_weld_number, r.map_item_id) for r in result.removed] == [("3", "id-C")]


def test_reconcile_respects_tolerance():
    old = [_weld_row(1, 0, 0, (0, 0, 0), map_item_id="id-A")]
    new = [_weld_row(7, 0, 0, (0, 0, 0.05))]   # nudged 0.05 units
    tight = reconcile_welds(old, new, tolerance=0.01)
    assert not tight.carried and len(tight.added) == 1 and len(tight.removed) == 1
    loose = reconcile_welds(old, new, tolerance=0.1)
    assert [c.map_item_id for c in loose.carried] == ["id-A"]
    assert not loose.added and not loose.removed


def test_reconcile_is_one_to_one():
    # two old welds near one new weld: only the nearest carries, no double-claim
    old = [_weld_row(1, 0, 0, (0, 0, 0), map_item_id="id-A"),
           _weld_row(2, 0, 0, (0, 0.08, 0), map_item_id="id-B")]
    new = [_weld_row(5, 0, 0, (0, 0.02, 0))]
    result = reconcile_welds(old, new, tolerance=0.1)
    assert len(result.carried) == 1
    assert result.carried[0].map_item_id == "id-A"   # nearest wins
    assert len(result.removed) == 1 and result.removed[0].map_item_id == "id-B"
