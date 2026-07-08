"""Plugin API for custom JTBD generator artefacts."""

from __future__ import annotations

import importlib
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from typing import Any, Literal, TypeAlias, cast

from ._types import GeneratedFile
from .normalize import NormalizedBundle, NormalizedJTBD


PluginScope: TypeAlias = Literal["bundle", "jtbd"]
PluginResult: TypeAlias = GeneratedFile | Iterable[GeneratedFile] | None
PluginEmitter: TypeAlias = Callable[["GeneratorPluginContext"], PluginResult]


@dataclass(frozen=True)
class GeneratorPluginContext:
	"""Context passed to a custom generator plugin."""

	bundle: NormalizedBundle
	jtbd: NormalizedJTBD | None
	scope: PluginScope
	plugin_name: str


@dataclass(frozen=True)
class GeneratorPlugin:
	"""Custom artefact emitter registered with the JTBD pipeline.

	``scope="bundle"`` plugins run once after built-in bundle generators.
	``scope="jtbd"`` plugins run once per normalized JTBD. Plugin output is
	coerced with the same rules as built-in generators: return ``None``, one
	``GeneratedFile``, or an iterable of ``GeneratedFile`` objects.
	"""

	name: str
	scope: PluginScope
	emit: PluginEmitter

	def __post_init__(self) -> None:
		if self.scope not in {"bundle", "jtbd"}:
			raise ValueError("GeneratorPlugin.scope must be 'bundle' or 'jtbd'")
		if not self.name:
			raise ValueError("GeneratorPlugin.name must be non-empty")


GeneratorPluginLike: TypeAlias = GeneratorPlugin | str


def load_generator_plugin(spec: str) -> GeneratorPlugin:
	"""Load a plugin from ``"module:attribute"`` import syntax."""

	module_name, sep, attr_name = spec.partition(":")
	if not sep or not module_name or not attr_name:
		raise ValueError("generator plugin spec must use 'module:attribute' syntax")
	try:
		module = importlib.import_module(module_name)
	except Exception as exc:  # noqa: BLE001 - normalize all import failures for CLI UX
		raise ValueError(f"could not import generator plugin module {module_name!r}: {exc}") from exc
	try:
		value = getattr(module, attr_name)
	except AttributeError as exc:
		raise ValueError(f"generator plugin {spec!r} does not exist") from exc
	return coerce_generator_plugin(value, default_name=spec)


def load_generator_plugins(
	plugins: Sequence[GeneratorPluginLike] | None,
) -> tuple[GeneratorPlugin, ...]:
	"""Normalize plugin objects/import specs into ``GeneratorPlugin`` records."""

	if not plugins:
		return ()
	return tuple(
		load_generator_plugin(plugin)
		if isinstance(plugin, str)
		else coerce_generator_plugin(plugin)
		for plugin in plugins
	)


def coerce_generator_plugin(
	value: Any,
	*,
	default_name: str | None = None,
) -> GeneratorPlugin:
	"""Accept the stable dataclass or a small object/callable shape.

	Supported shapes:
	* ``GeneratorPlugin(name=..., scope=..., emit=...)``
	* object with ``name``, ``scope``, and ``generate`` or ``emit``
	* callable with ``scope`` and optional ``name`` attributes
	* zero-argument factory returning one of the above
	"""

	if isinstance(value, GeneratorPlugin):
		return value
	if callable(value) and not hasattr(value, "scope"):
		try:
			created = value()
		except TypeError:
			created = None
		if created is not None and created is not value:
			return coerce_generator_plugin(created, default_name=default_name)

	scope = getattr(value, "scope", None)
	if scope not in {"bundle", "jtbd"}:
		raise ValueError("generator plugin must declare scope='bundle' or scope='jtbd'")
	name = str(getattr(value, "name", default_name or getattr(value, "__name__", "plugin")))
	emit = getattr(value, "emit", None) or getattr(value, "generate", None)
	if emit is None and callable(value):
		emit = value
	if not callable(emit):
		raise ValueError("generator plugin must expose an emit(ctx) or generate(ctx) callable")
	return GeneratorPlugin(name=name, scope=scope, emit=cast(PluginEmitter, emit))


__all__ = [
	"GeneratorPlugin",
	"GeneratorPluginContext",
	"GeneratorPluginLike",
	"PluginEmitter",
	"PluginResult",
	"PluginScope",
	"coerce_generator_plugin",
	"load_generator_plugin",
	"load_generator_plugins",
]
