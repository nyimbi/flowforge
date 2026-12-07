"""Alembic bundle round-trips on SQLite (RLS skipped) and Postgres-if-available."""

from __future__ import annotations

import os
import runpy
import sys
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect
from sqlalchemy.dialects.postgresql import JSONB

from flowforge_sqlalchemy.alembic_bundle import BUNDLE_DIR, VERSIONS_DIR
from flowforge_sqlalchemy.base import JsonB

EXPECTED_TABLES = {
	"workflow_definitions",
	"workflow_definition_versions",
	"workflow_instances",
	"workflow_instance_tokens",
	"workflow_events",
	"workflow_saga_steps",
	"workflow_instance_quarantine",
	"business_calendars",
	"pending_signals",
	"workflow_instance_snapshots",
}


def _alembic_cfg(url: str) -> Config:
	cfg = Config()
	# script_location holds env.py + script.py.mako; versions live in the
	# nested versions/ directory.
	cfg.set_main_option("script_location", BUNDLE_DIR)
	cfg.set_main_option("version_locations", VERSIONS_DIR)
	cfg.set_main_option("path_separator", "os")
	cfg.set_main_option("sqlalchemy.url", url)
	return cfg


def test_versions_dir_points_at_bundle() -> None:
	p = Path(VERSIONS_DIR)
	assert p.is_dir(), f"versions dir missing: {p}"
	assert (p / "r1_initial.py").is_file()


def test_jsonb_uses_postgres_jsonb_type() -> None:
	seen: list[Any] = []

	class Dialect:
		name = "postgresql"

		def type_descriptor(self, typ: Any) -> Any:
			seen.append(typ)
			return typ

	typ = JsonB().load_dialect_impl(Dialect())

	assert isinstance(typ, JSONB)
	assert seen == [typ]


def test_alembic_env_runs_offline(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
	events: list[str] = []

	class FakeConfig:
		config_file_name = str(tmp_path / "alembic.ini")

		def get_main_option(self, key: str) -> str:
			assert key == "sqlalchemy.url"
			return "sqlite:///offline.db"

	class FakeContext:
		config = FakeConfig()

		def is_offline_mode(self) -> bool:
			return True

		def configure(self, **kwargs: Any) -> None:
			events.append(f"configure:{kwargs['url']}")
			assert kwargs["literal_binds"] is True

		@contextmanager
		def begin_transaction(self):
			events.append("begin")
			yield
			events.append("end")

		def run_migrations(self) -> None:
			events.append("migrate")

	monkeypatch.setattr("logging.config.fileConfig", lambda filename: events.append(filename))
	monkeypatch.setitem(sys.modules, "alembic", SimpleNamespace(context=FakeContext()))

	runpy.run_module(
		"flowforge_sqlalchemy.alembic_bundle.env",
		run_name="__flowforge_alembic_env_offline__",
	)

	assert events == [
		str(tmp_path / "alembic.ini"),
		"configure:sqlite:///offline.db",
		"begin",
		"migrate",
		"end",
	]


def test_alembic_env_runs_online(monkeypatch: pytest.MonkeyPatch) -> None:
	events: list[str] = []

	class FakeConfig:
		config_file_name = None
		config_ini_section = "alembic"

		def get_section(self, section: str) -> dict[str, str]:
			assert section == "alembic"
			return {"sqlalchemy.url": "sqlite:///online.db"}

	class FakeContext:
		config = FakeConfig()

		def is_offline_mode(self) -> bool:
			return False

		def configure(self, **kwargs: Any) -> None:
			events.append("configure")
			assert kwargs["connection"] == "connection"

		@contextmanager
		def begin_transaction(self):
			events.append("begin")
			yield
			events.append("end")

		def run_migrations(self) -> None:
			events.append("migrate")

	class FakeConnection:
		def __enter__(self) -> str:
			events.append("connect")
			return "connection"

		def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
			events.append("disconnect")

	class FakeConnectable:
		def connect(self) -> FakeConnection:
			return FakeConnection()

	def fake_engine_from_config(
		section: dict[str, str],
		*,
		prefix: str,
		poolclass: object,
	) -> FakeConnectable:
		assert section == {"sqlalchemy.url": "sqlite:///online.db"}
		assert prefix == "sqlalchemy."
		assert poolclass is not None
		return FakeConnectable()

	import sqlalchemy

	monkeypatch.setattr(sqlalchemy, "engine_from_config", fake_engine_from_config)
	monkeypatch.setitem(sys.modules, "alembic", SimpleNamespace(context=FakeContext()))

	runpy.run_module(
		"flowforge_sqlalchemy.alembic_bundle.env",
		run_name="__flowforge_alembic_env_online__",
	)

	assert events == ["connect", "configure", "begin", "migrate", "end", "disconnect"]


def test_sqlite_upgrade_then_downgrade_roundtrip(tmp_path: Path) -> None:
	db_path = tmp_path / "ff.sqlite"
	url = f"sqlite:///{db_path}"
	cfg = _alembic_cfg(url)

	command.upgrade(cfg, "r1_initial")

	engine = create_engine(url)
	insp = inspect(engine)
	tables_after_up = set(insp.get_table_names())
	missing = EXPECTED_TABLES - tables_after_up
	assert not missing, f"upgrade missed tables: {missing}"
	engine.dispose()

	command.downgrade(cfg, "base")

	engine = create_engine(url)
	insp = inspect(engine)
	tables_after_down = set(insp.get_table_names())
	# Alembic's own bookkeeping table can remain; everything we created
	# must be gone.
	leftover = EXPECTED_TABLES & tables_after_down
	assert not leftover, f"downgrade left tables behind: {leftover}"
	engine.dispose()


def test_r11_deployments_migration(monkeypatch: pytest.MonkeyPatch) -> None:
	"""r11 chains from r10 and emits/removes the rollout table (P1)."""
	import importlib

	migration = importlib.import_module(
		"flowforge_sqlalchemy.alembic_bundle.versions.r11_deployments"
	)
	calls: list[tuple[str, Any]] = []

	class FakeOp:
		@staticmethod
		def create_table(name: str, *columns: Any, **kwargs: Any) -> None:
			calls.append(("create_table", name))

		@staticmethod
		def create_index(name: str, table: str, columns: list[str]) -> None:
			calls.append(("create_index", name))

		@staticmethod
		def drop_index(name: str, *, table_name: str) -> None:
			calls.append(("drop_index", name))

		@staticmethod
		def drop_table(name: str) -> None:
			calls.append(("drop_table", name))

	monkeypatch.setattr(migration, "op", FakeOp)
	assert migration.revision == "r11_deployments"
	assert migration.down_revision == "r10_outbox_updated_at"
	migration.upgrade()
	assert calls == [
		("create_table", "workflow_deployments"),
		("create_index", "ix_workflow_deployments_key"),
	]
	calls.clear()
	migration.downgrade()
	assert calls == [
		("drop_index", "ix_workflow_deployments_key"),
		("drop_table", "workflow_deployments"),
	]


def test_r12_active_index_migration(monkeypatch: pytest.MonkeyPatch) -> None:
	"""r12 chains from r11 and emits/removes the partial active index."""
	import importlib

	migration = importlib.import_module(
		"flowforge_sqlalchemy.alembic_bundle.versions.r12_instances_active_index"
	)
	calls: list[tuple[str, Any]] = []

	class FakeOp:
		@staticmethod
		def create_index(name: str, table: str, columns: list[str], **kwargs: Any) -> None:
			calls.append(("create_index", name))

		@staticmethod
		def drop_index(name: str, *, table_name: str) -> None:
			calls.append(("drop_index", name))

	monkeypatch.setattr(migration, "op", FakeOp)
	assert migration.down_revision == "r11_deployments"
	migration.upgrade()
	assert calls == [("create_index", "ix_instances_active")]
	calls.clear()
	migration.downgrade()
	assert calls == [("drop_index", "ix_instances_active")]


def test_r13_connector_enablement_migration(monkeypatch: pytest.MonkeyPatch) -> None:
	"""r13 chains from r12 and creates the enablement table."""
	import importlib

	migration = importlib.import_module(
		"flowforge_sqlalchemy.alembic_bundle.versions.r13_connector_enablement"
	)
	calls: list[str] = []

	class FakeOp:
		@staticmethod
		def create_table(name: str, *columns: Any, **kwargs: Any) -> None:
			calls.append(name)

		@staticmethod
		def drop_table(name: str) -> None:
			calls.append(name)

	monkeypatch.setattr(migration, "op", FakeOp)
	assert migration.down_revision == "r12_instances_active_index"
	migration.upgrade()
	assert calls == ["workflow_connector_enablement"]
	calls.clear()
	migration.downgrade()
	assert calls == ["workflow_connector_enablement"]


@pytest.mark.skipif(
	not os.environ.get("FLOWFORGE_TEST_PG_URL"),
	reason="postgres URL not provided (set FLOWFORGE_TEST_PG_URL to enable)",
)
def _create_db_sql(name: str):
	"""CREATE DATABASE with the name quoted as an identifier, never interpolated."""
	from psycopg2 import sql

	return sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name))


def _drop_db_sql(name: str):
	from psycopg2 import sql

	return sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(name))

@contextmanager
def _scratch_database(admin_url: str):
	"""Create an empty, uniquely named database and drop it afterwards.

	The round trip ends with a downgrade to base, which drops every table it
	created. Running it in a database the developer also uses would delete that
	data, so the test always gets its own database.
	"""
	import uuid

	import psycopg2

	name = f"ff_alembic_{uuid.uuid4().hex[:12]}"
	base, _, _ = admin_url.rpartition("/")
	admin = psycopg2.connect(base.replace("postgresql+psycopg2://", "postgresql://") + "/postgres")
	admin.autocommit = True
	try:
		with admin.cursor() as cur:
			cur.execute(_create_db_sql(name))
		yield f"{base}/{name}"
	finally:
		with admin.cursor() as cur:
			cur.execute(_drop_db_sql(name))
		admin.close()


def test_postgres_upgrade_roundtrip() -> None:
	admin_url = os.environ["FLOWFORGE_TEST_PG_URL"]
	with _scratch_database(admin_url) as url:
		cfg = _alembic_cfg(url)
		command.upgrade(cfg, "r1_initial")
		engine = create_engine(url)
		insp = inspect(engine)
		tables = set(insp.get_table_names())
		assert EXPECTED_TABLES.issubset(tables)
		engine.dispose()
		command.downgrade(cfg, "base")


def test_r14_research_sus_migration(monkeypatch: pytest.MonkeyPatch) -> None:
	"""r14 chains from r13 and creates the SUS table."""
	import importlib

	migration = importlib.import_module(
		"flowforge_sqlalchemy.alembic_bundle.versions.r14_research_sus"
	)
	calls: list[str] = []

	class FakeOp:
		@staticmethod
		def create_table(name: str, *columns: Any, **kwargs: Any) -> None:
			calls.append(name)

		@staticmethod
		def drop_table(name: str) -> None:
			calls.append(name)

	monkeypatch.setattr(migration, "op", FakeOp)
	assert migration.down_revision == "r13_connector_enablement"
	migration.upgrade()
	assert calls == ["workflow_research_sus"]
	calls.clear()
	migration.downgrade()
	assert calls == ["workflow_research_sus"]


def test_r17_i18n_catalog_migration(monkeypatch: pytest.MonkeyPatch) -> None:
	"""r17 chains from r16 and creates the i18n catalog table."""
	import importlib

	migration = importlib.import_module(
		"flowforge_sqlalchemy.alembic_bundle.versions.r17_i18n_catalog"
	)
	calls: list[str] = []

	class FakeOp:
		@staticmethod
		def create_table(name: str, *columns: Any, **kwargs: Any) -> None:
			calls.append(name)

		@staticmethod
		def drop_table(name: str) -> None:
			calls.append(name)

	monkeypatch.setattr(migration, "op", FakeOp)
	assert migration.down_revision == "r16_key_metadata"
	migration.upgrade()
	assert calls == ["i18n_catalog"]
	calls.clear()
	migration.downgrade()
	assert calls == ["i18n_catalog"]
