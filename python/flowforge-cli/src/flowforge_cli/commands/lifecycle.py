"""Lifecycle commands: version, doctor and completion (CLI UX audit 2026-07-08)."""

from __future__ import annotations

import os
import sys
from importlib.metadata import PackageNotFoundError, version as package_version
from typing import Annotated, Literal

import typer

from .._ux import console, error, state


def register(app: typer.Typer) -> None:
	app.command("version", help="Print the installed flowforge version.")(version_cmd)
	app.command("doctor", help="Check the local flowforge runtime and report fixes.")(doctor_cmd)
	app.command("completion", help="Show shell completion setup instructions.")(completion_cmd)


def version_cmd() -> None:
	"""Print the installed version of the CLI package.

	Example: ``flowforge version``
	"""
	try:
		installed = package_version("flowforge-cli")
	except PackageNotFoundError:
		installed = "unknown"
	console.print(f"flowforge {installed} (python {sys.version.split()[0]})")


def doctor_cmd() -> None:
	"""Check Python, packages and environment, with a fix for each failure.

	Example: ``flowforge doctor``
	"""
	checks: list[tuple[str, bool, str]] = [
		("python 3.11 or newer", sys.version_info >= (3, 11),
		 "Install Python 3.11+ from python.org or your package manager."),
	]
	for module, hint in (
		("flowforge", "Install the workspace with `uv sync`."),
		("typer", "Install the workspace with `uv sync`."),
		("rich", "Install the workspace with `uv sync`."),
	):
		try:
			__import__(module)
			checks.append((f"package {module}", True, ""))
		except ImportError:
			checks.append((f"package {module}", False, hint))
	checks.append((
		"database URL configured",
		bool(os.environ.get("FLOWFORGE_DATABASE_URL")),
		"Export FLOWFORGE_DATABASE_URL to enable durable stores.",
	))
	failures = 0
	for label, ok, hint in checks:
		mark = "ok" if ok else "missing"
		console.print(f"[bold]{label}[/]: {mark}", markup=True)
		if not ok:
			failures += 1
			console.print(f"  Hint: {hint}")
	if failures:
		error("Environment check found issues.", why=f"{failures} check(s) failed.",
		      next_step="Apply the hints above, then run `flowforge doctor` again.")
		raise typer.Exit(1)
	if not state.quiet:
		console.print("[bold green]Environment ready[/].", markup=True)


def completion_cmd(
	shell: Annotated[
		Literal["bash", "zsh", "fish"],
		typer.Option("--shell", help="Shell to configure."),
	] = "bash",
) -> None:
	"""Print completion setup steps for *shell*.

	Example: ``flowforge completion --shell zsh``
	"""
	command = {
		"bash": "_FLOWFORGE_COMPLETE=bash_source flowforge > ~/.flowforge-completion.bash",
		"zsh": "_FLOWFORGE_COMPLETE=zsh_source flowforge > ~/.flowforge-completion.zsh",
		"fish": "_FLOWFORGE_COMPLETE=fish_source flowforge > ~/.config/fish/completions/flowforge.fish",
	}[shell]
	console.print(f"# {shell} completion")
	console.print(command)
	console.print(f"# Then source it in your {shell} startup file.")
