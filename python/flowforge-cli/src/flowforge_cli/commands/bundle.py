"""Signed definition bundle CLI (U40)."""

from __future__ import annotations

import hashlib
import hmac
import json
from pathlib import Path
from typing import Any

import typer

from .._io import load_structured


class _HmacSigner:
    def __init__(self, secret: bytes) -> None:
        self.secret = secret

    def sign(self, payload: bytes) -> str:
        return hmac.new(self.secret, payload, hashlib.sha256).hexdigest()

    def verify(self, payload: bytes, signature: str) -> bool:
        return hmac.compare_digest(self.sign(payload), signature)


def register(app: typer.Typer) -> None:
    bundle_app = typer.Typer(help="Build and verify signed definition bundles.")
    bundle_app.command("build")(build_cmd)
    bundle_app.command("verify")(verify_cmd)
    app.add_typer(bundle_app, name="bundle")


def build_cmd(
    defs: list[Path] = typer.Option(..., "--def", exists=True, dir_okay=False,
                                    help="Workflow definition files."),
    out: Path = typer.Option(..., "--out", help="Output bundle JSON file."),
    secret: str = typer.Option(..., "--secret", help="HMAC secret for signing."),
) -> None:
    """Build a signed bundle from *defs*."""
    from flowforge.dsl.bundle import build_bundle

    document = build_bundle(
        [load_structured(path) for path in defs], signer=_HmacSigner(secret.encode()),
    )
    out.write_text(json.dumps(document, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    typer.echo(f"built {out} with {len(document['definitions'])} definitions")


def verify_cmd(
    file: Path = typer.Option(..., "--file", exists=True, dir_okay=False,
                              help="Signed bundle JSON file."),
    secret: str = typer.Option(..., "--secret", help="HMAC secret for verification."),
) -> None:
    """Verify a signed bundle and print its definition keys."""
    from flowforge.dsl.bundle import BundleInvalid, verify_bundle

    try:
        definitions = verify_bundle(
            load_structured(file), verifier=_HmacSigner(secret.encode()),
        )
    except BundleInvalid as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(2) from exc
    typer.echo(f"verified {len(definitions)} definitions: " + ", ".join(d.key for d in definitions))
PY
python3 - <<'PY'
from pathlib import Path
p=Path('python/flowforge-cli/src/flowforge_cli/main.py'); s=p.read_text()
s=s.replace('''	audit_2026_health,
''','''	audit_2026_health,
	bundle,
''',1)
s=s.replace('''lifecycle.register(app)
''','''bundle.register(app)
lifecycle.register(app)
''',1)
p.write_text(s)
PY
cat > python/flowforge-cli/tests/test_bundle_cli.py <<'PY'
"""U40: bundle build and verify CLI."""

from __future__ import annotations

import json

from typer.testing import CliRunner

from flowforge_cli.main import app

DEFINITION = {
    "key": "claim", "version": "1.0.0", "subject_kind": "claim", "initial_state": "draft",
    "states": [{"name": "draft", "kind": "automatic"},
               {"name": "done", "kind": "terminal_success"}],
    "transitions": [{"id": "t1", "from_state": "draft", "to_state": "done", "event": "go"}],
}


def test_bundle_round_trip(tmp_path):
    runner = CliRunner()
    definition = tmp_path / "def.json"
    definition.write_text(json.dumps(DEFINITION))
    bundle = tmp_path / "bundle.json"
    built = runner.invoke(app, ["bundle", "build", "--def", str(definition),
                                "--out", str(bundle), "--secret", "s"])
    assert built.exit_code == 0, built.output
    verified = runner.invoke(app, ["bundle", "verify", "--file", str(bundle),
                                   "--secret", "s"])
    assert verified.exit_code == 0, verified.output
    assert "verified 1 definitions: claim" in verified.output
    failed = runner.invoke(app, ["bundle", "verify", "--file", str(bundle),
                                 "--secret", "wrong"])
    assert failed.exit_code == 2
PY
cd python/flowforge-cli && uv run pytest tests/test_bundle_cli.py -q --tb=short 2>&1 | tail -8