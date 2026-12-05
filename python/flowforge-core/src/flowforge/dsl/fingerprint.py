"""Content fingerprint of a workflow definition.

The hash covers the canonical JSON form of the parsed definition, so two
files that parse to the same definition share a fingerprint whatever their
key order or whitespace. Hosts pin these at deploy time and compare them at
startup to detect drift.
"""

from __future__ import annotations

import hashlib
import json

from .workflow_def import WorkflowDef


def definition_fingerprint(wd: WorkflowDef) -> str:
	canonical = json.dumps(
		wd.model_dump(mode="json", exclude_none=True),
		sort_keys=True,
		separators=(",", ":"),
	)
	return "sha256:" + hashlib.sha256(canonical.encode("utf-8")).hexdigest()


__all__ = ["definition_fingerprint"]
