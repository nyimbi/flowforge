from __future__ import annotations

import uuid

from flowforge.ids import new_id


def test_new_id_is_uuid7() -> None:
	value = new_id()
	parsed = uuid.UUID(value)
	assert parsed.version == 7
