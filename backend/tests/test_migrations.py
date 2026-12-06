import pytest
from alembic.autogenerate import compare_metadata
from alembic.runtime.migration import MigrationContext
from sqlalchemy import create_engine, inspect

from loomform import migrate
from loomform.config import Settings
from loomform.context import build_context
from loomform.models import Base


@pytest.fixture
def engine(tmp_path):
    return create_engine(f"sqlite:///{tmp_path}/m.db")


def test_migrations_create_exactly_the_model_schema(engine):
    migrate.upgrade(engine=engine)
    with engine.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn), Base.metadata)
    assert diff == [], f"models and migrations disagree: {diff}"


def test_upgrade_is_repeatable_and_reports_head(engine):
    assert migrate.current_revision(engine) is None and not migrate.is_up_to_date(engine)
    migrate.upgrade(engine=engine)
    migrate.upgrade(engine=engine)
    assert migrate.is_up_to_date(engine)
    assert {"users", "jobs", "assets", "invites", "sessions", "system_state"} <= set(inspect(engine).get_table_names())


def test_downgrade_to_base_removes_tables(engine):
    from alembic import command
    migrate.upgrade(engine=engine)
    command.downgrade(migrate._config(engine), "base")
    assert "users" not in inspect(engine).get_table_names()


def test_single_head():
    from alembic.script import ScriptDirectory
    assert len(ScriptDirectory.from_config(migrate._config()).get_heads()) == 1


def test_prod_refuses_unmigrated_database(tmp_path):
    s = Settings(env="prod", cookie_secure=True, database_url=f"sqlite:///{tmp_path}/p.db", data_dir=tmp_path, _env_file=None)
    with pytest.raises(RuntimeError, match="migrate"):
        build_context(s)
    migrate.upgrade(url=s.database_url)
    assert build_context(s).db.is_up_to_date()


def test_cli_migrate_and_status(tmp_path, monkeypatch, capsys):
    import sys
    from loomform import cli
    from loomform.config import get_settings
    monkeypatch.setenv("LOOMFORM_DATABASE_URL", f"sqlite:///{tmp_path}/c.db")
    monkeypatch.setenv("LOOMFORM_DATA_DIR", str(tmp_path))
    get_settings.cache_clear()
    try:
        monkeypatch.setattr(sys, "argv", ["loomform", "db-status"])
        with pytest.raises(SystemExit) as e:
            cli.main()
        assert e.value.code == 1 and "NEEDS MIGRATION" in capsys.readouterr().out
        monkeypatch.setattr(sys, "argv", ["loomform", "migrate"])
        cli.main()
        monkeypatch.setattr(sys, "argv", ["loomform", "db-status"])
        with pytest.raises(SystemExit) as e:
            cli.main()
        assert e.value.code == 0
    finally:
        get_settings.cache_clear()
