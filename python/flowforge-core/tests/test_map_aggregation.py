from flowforge.engine.map_items import record_map_item_result


def test_map_aggregation_preserves_order_and_tracks_completion():
	ctx = {}
	s1 = record_map_item_result(ctx, map_key="m1", index=1, total=3, value="b")
	assert s1["status"] == "pending"
	s2 = record_map_item_result(ctx, map_key="m1", index=0, total=3, value="a")
	assert s2["status"] == "pending"
	s3 = record_map_item_result(ctx, map_key="m1", index=2, total=3, value="c")
	assert s3["status"] == "completed"
	assert s3["results"] == ["a", "b", "c"]
	assert s3["completed"] == 3


def test_map_aggregation_duplicate_index_does_not_double_count():
	ctx = {}
	record_map_item_result(ctx, map_key="m1", index=0, total=2, value="a")
	s = record_map_item_result(ctx, map_key="m1", index=0, total=2, value="a2")
	assert s["completed"] == 1
	assert s["results"][0] == "a2"
