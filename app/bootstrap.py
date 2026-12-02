"""Safe, idempotent database initialisation.

Render's free tier restarts and redeploys containers at will, so the startup
path must never drop or recreate data. :func:`init_database` therefore:

1. Runs Alembic migrations when asked (the production path).
2. Falls back to ``db.create_all()`` only when Alembic cannot run - that is,
   before the first migration exists or when the migration tooling is missing.
3. Stamps the Alembic revision whenever the schema was produced by
   ``create_all`` instead, so a later ``alembic upgrade`` is a no-op rather than
   a "table already exists" conflict.
4. Adds newly introduced **nullable** columns as a local-development
   convenience net; existing data and NOT NULL columns are never touched.

Every step is idempotent: running it twice is a no-op the second time.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from flask import current_app
from sqlalchemy import inspect, text

from app.extensions import db, migrate

#: Tables Linkora owns. Used by the health check to verify the schema exists.
CORE_TABLES = ("links", "clicks", "settings")


@dataclass
class InitResult:
    """Outcome of an initialisation pass."""

    created: list[str] = field(default_factory=list)
    added_columns: list[str] = field(default_factory=list)
    migrated: bool = False
    stamped: bool = False

    def summary(self) -> str:
        parts = []
        if self.created:
            parts.append("created: " + ", ".join(sorted(self.created)))
        if self.added_columns:
            parts.append("columns added: " + ", ".join(sorted(self.added_columns)))
        if self.migrated:
            parts.append("alembic upgrade applied")
        if self.stamped:
            parts.append("alembic version stamped at head")
        return "init-database " + ("; ".join(parts) if parts else "nothing to do")


def init_database(run_migrations: bool = False) -> InitResult:
    """Initialise the schema idempotently.

    :param run_migrations: when ``True`` (the production path used by
        :mod:`run`), Alembic owns schema creation and ``create_all`` is only a
        fallback. When ``False`` (tests and ``flask init-db``), the models
        create the tables and the revision is stamped.
    """
    result = InitResult()
    existing = set(inspect(db.engine).get_table_names())
    model_tables = {table.name for table in db.metadata.sorted_tables}
    schema_present = bool(existing & model_tables)

    if run_migrations:
        result.migrated = _run_migrations(schema_present)
        if not result.migrated and not schema_present:
            # Alembic unavailable or unconfigured: create from the models.
            result.created = _create_all_missing(existing)
            result.stamped = _stamp_head()
    else:
        result.created = _create_all_missing(existing)
        # Stamp whenever the schema exists but has no recorded revision, so a
        # later `alembic upgrade` never tries to replay the initial migration.
        if (result.created or schema_present) and _current_revision() is None:
            result.stamped = _stamp_head()

    result.added_columns = _sync_missing_columns(
        set(inspect(db.engine).get_table_names())
    )
    return result


# ----------------------------------------------------------------------
# Steps
# ----------------------------------------------------------------------
def _create_all_missing(existing: set[str]) -> list[str]:
    """Create only the tables that are absent. Never drops or alters anything."""
    missing = [t.name for t in db.metadata.sorted_tables if t.name not in existing]
    if not missing:
        return []
    db.create_all()
    current_app.logger.info("Created missing tables: %s", ", ".join(missing))
    return missing


def _run_migrations(schema_present: bool) -> bool:
    """Apply pending Alembic migrations.

    Returns ``True`` only when a migration was actually applied, so the startup
    log distinguishes "upgraded" from "already current".

    When the tables exist but ``alembic_version`` is empty (an installation
    created by ``create_all``, or an interrupted first deploy) the schema is
    *adopted* by stamping HEAD instead of replaying the initial migration.
    """
    from flask_migrate import upgrade

    current = _current_revision()
    head = _head_revision()

    if schema_present and current is None:
        stamped = _stamp_head()
        if stamped:
            current_app.logger.info(
                "Existing schema had no Alembic revision; stamped head and "
                "skipped replaying migrations."
            )
        return stamped

    if head is not None and current == head:
        return False  # already up to date

    try:
        upgrade()
        return True
    except Exception as exc:
        current_app.logger.warning("Alembic upgrade failed: %s", exc)
        return False


def _head_revision() -> str | None:
    """Return the newest revision defined by the migration scripts."""
    try:
        from alembic.script import ScriptDirectory

        return ScriptDirectory.from_config(migrate.get_config()).get_current_head()
    except Exception:  # pragma: no cover - unreadable migrations directory
        return None


def _stamp_head() -> bool:
    """Record the current schema as being at Alembic revision HEAD."""
    try:
        from alembic.runtime.migration import MigrationContext
        from alembic.script import ScriptDirectory

        script = ScriptDirectory.from_config(migrate.get_config())
        head = script.get_current_head()
        if not head:
            return False

        with db.engine.begin() as connection:
            context = MigrationContext.configure(connection)
            if context.get_current_revision() == head:
                return False
            context.stamp(script, head)

        current_app.logger.info("Stamped Alembic revision at %s", head)
        return True
    except Exception as exc:  # pragma: no cover - depends on migration state
        current_app.logger.warning("Could not stamp Alembic revision: %s", exc)
        return False


def _current_revision() -> str | None:
    """Return the revision recorded in ``alembic_version``, if any."""
    try:
        from alembic.runtime.migration import MigrationContext

        with db.engine.connect() as connection:
            return MigrationContext.configure(connection).get_current_revision()
    except Exception:  # pragma: no cover - alembic_version table missing
        return None


def _sync_missing_columns(existing_tables: set[str]) -> list[str]:
    """Add nullable columns the models define but the schema lacks.

    A development convenience only: PostgreSQL deployments are migrated with
    Alembic. NOT NULL columns are deliberately skipped because no safe default
    can be invented for existing rows.
    """
    inspector = inspect(db.engine)
    added: list[str] = []

    for table in db.metadata.sorted_tables:
        if table.name not in existing_tables:
            continue

        live_columns = {col["name"] for col in inspector.get_columns(table.name)}
        for column in table.columns:
            if column.name in live_columns or column.primary_key or not column.nullable:
                continue

            ddl = _compile_add_column(table.name, column)
            try:
                db.session.execute(text(ddl))
                db.session.commit()
                added.append(f"{table.name}.{column.name}")
            except Exception as exc:  # pragma: no cover - defensive
                db.session.rollback()
                current_app.logger.warning(
                    "Could not add column %s.%s: %s", table.name, column.name, exc
                )
    return added


def _compile_add_column(table_name: str, column) -> str:
    from sqlalchemy.schema import CreateColumn

    ddl = str(CreateColumn(column).compile(dialect=db.engine.dialect))
    return f"ALTER TABLE {table_name} ADD COLUMN {ddl}"


def healthcheck() -> dict:
    """Report database connectivity and schema readiness.

    Returns a dict with ``database`` (``up``/``degraded``/``down``) and the list
    of core tables found. The health endpoint must never be the reason a deploy
    fails, hence the wide exception handling.
    """
    status = {"database": "down", "tables": [], "error": None}
    try:
        db.session.execute(text("SELECT 1"))
        names = set(inspect(db.engine).get_table_names())
        status["tables"] = sorted(t for t in CORE_TABLES if t in names)
        status["database"] = "up" if CORE_TABLES[0] in names else "degraded"
    except Exception as exc:  # pragma: no cover - depends on the live database
        status["error"] = type(exc).__name__
    finally:
        try:
            db.session.remove()
        except Exception:  # pragma: no cover
            pass
    return status
