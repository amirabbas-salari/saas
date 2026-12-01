import json
import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest
from django.core.exceptions import ImproperlyConfigured

from config.database import POSTGRES_REQUIRED, database_config
from config.environment import load_environment

PG = {
    "POSTGRES_DB": "sample",
    "POSTGRES_USER": "sample-user",
    "POSTGRES_PASSWORD": "test-only-password",
    "POSTGRES_HOST": "localhost",
}


def test_unconfigured_database_defaults_to_project_sqlite(tmp_path):
    assert database_config(tmp_path, {}) == {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": tmp_path / "db.sqlite3",
    }


@pytest.mark.parametrize("key", POSTGRES_REQUIRED)
@pytest.mark.parametrize("missing_value", [None, "", " \t "])
def test_any_missing_or_blank_required_value_selects_sqlite(tmp_path, key, missing_value):
    env = {**PG, "POSTGRES_PORT": "5432"}
    if missing_value is None:
        env.pop(key)
    else:
        env[key] = missing_value
    assert database_config(tmp_path, env)["ENGINE"] == "django.db.backends.sqlite3"


@pytest.mark.parametrize("port", [None, "", "   ", "5433"])
def test_complete_postgres_config_selects_postgres_with_optional_port(tmp_path, port):
    env = PG.copy()
    if port is not None:
        env["POSTGRES_PORT"] = port
    config = database_config(tmp_path, env)
    assert config["ENGINE"] == "django.db.backends.postgresql"
    assert config["NAME"] == "sample" and config["USER"] == "sample-user"
    assert config["HOST"] == "localhost" and config["PASSWORD"] == PG["POSTGRES_PASSWORD"]
    assert config["PORT"] == ("5433" if port == "5433" else "5432")


def test_postgres_password_keeps_significant_whitespace_and_special_characters(tmp_path):
    password = "  literal-${VALUE}#with spaces  "
    assert database_config(tmp_path, {**PG, "POSTGRES_PASSWORD": password})["PASSWORD"] == password


@pytest.mark.parametrize("port", ["0", "65536", "abc", "5432.0", "-1", "٥٤٣٢"])
def test_invalid_complete_postgres_config_fails_instead_of_falling_back(tmp_path, port):
    with pytest.raises(ImproperlyConfigured, match="POSTGRES_PORT"):
        database_config(tmp_path, {**PG, "POSTGRES_PORT": port})


def test_legacy_sqlite_override_remains_available_locally(tmp_path):
    assert database_config(tmp_path, {**PG, "USE_SQLITE": "1"})["ENGINE"].endswith("sqlite3")


def test_required_postgres_fails_closed_without_disclosing_credentials(tmp_path):
    with pytest.raises(ImproperlyConfigured) as exc:
        database_config(tmp_path, {"POSTGRES_PASSWORD": "do-not-print-this"}, require_postgres=True)
    assert "POSTGRES_DB" in str(exc.value)
    assert "do-not-print-this" not in str(exc.value)


def test_required_postgres_rejects_explicit_sqlite_override(tmp_path):
    with pytest.raises(ImproperlyConfigured, match="USE_SQLITE"):
        database_config(tmp_path, {**PG, "USE_SQLITE": "1"}, require_postgres=True)


def test_dotenv_loads_without_shell_exports_and_never_interpolates_password(tmp_path):
    path = tmp_path / ".env"
    path.write_text('POSTGRES_DB=from-file\nPOSTGRES_PASSWORD="literal-${VALUE} # password"\n')
    with patch.dict(os.environ, {}, clear=True):
        load_environment(path)
        assert os.environ["POSTGRES_DB"] == "from-file"
        assert os.environ["POSTGRES_PASSWORD"] == "literal-${VALUE} # password"


def test_deployment_environment_takes_priority_even_when_empty(tmp_path):
    path = tmp_path / ".env"
    path.write_text("POSTGRES_DB=from-file\nPOSTGRES_USER=from-file\n")
    with patch.dict(os.environ, {"POSTGRES_DB": "deployment", "POSTGRES_USER": ""}, clear=True):
        load_environment(path)
        assert os.environ["POSTGRES_DB"] == "deployment"
        assert os.environ["POSTGRES_USER"] == ""


def test_absent_dotenv_does_not_search_parent_directories(tmp_path):
    parent = tmp_path / ".env"
    parent.write_text("POSTGRES_DB=must-not-load\n")
    child = tmp_path / "nested"
    child.mkdir()
    with patch.dict(os.environ, {}, clear=True):
        load_environment(child / ".env")
        assert "POSTGRES_DB" not in os.environ


SETTINGS_SCRIPT = """
import importlib
import json
import os
import sys
from pathlib import Path
import config.environment as environment

environment.BASE_DIR = Path(sys.argv[1])
environment.load_environment()
module = importlib.import_module(os.environ.get('DJANGO_SETTINGS_MODULE', 'config.settings.local'))
config = module.DATABASES['default']
print(json.dumps({key: str(config.get(key, '')) for key in ['ENGINE', 'NAME', 'HOST', 'PORT']}))
"""


def settings_process(tmp_path, dotenv="", **overrides):
    (tmp_path / ".env").write_text(dotenv)
    env = {
        key: value
        for key, value in os.environ.items()
        if not (
            key.startswith("POSTGRES_")
            or key.startswith("DJANGO_")
            or key in {"USE_SQLITE", "TEST_POSTGRES", "PYTHON_DOTENV_DISABLED"}
        )
    }
    return subprocess.run(
        [sys.executable, "-c", SETTINGS_SCRIPT, str(tmp_path)],
        env={**env, **overrides},
        cwd=Path(__file__).resolve().parents[1],
        capture_output=True,
        text=True,
        check=False,
    )


def test_local_settings_use_sqlite_without_flag_or_env_values(tmp_path):
    result = settings_process(tmp_path)
    assert result.returncode == 0, result.stderr
    data = json.loads(result.stdout)
    assert data["ENGINE"] == "django.db.backends.sqlite3"
    assert data["NAME"] == str(tmp_path / "db.sqlite3")


def test_local_settings_switch_from_dotenv_and_honor_deployment_override(tmp_path):
    dotenv = "\n".join(f"{key}={value}" for key, value in PG.items())
    result = settings_process(tmp_path, dotenv, POSTGRES_DB="deployment-db")
    assert result.returncode == 0, result.stderr
    data = json.loads(result.stdout)
    assert data["ENGINE"] == "django.db.backends.postgresql"
    assert data["NAME"] == "deployment-db" and data["PORT"] == "5432"


def test_dotenv_can_select_settings_module_before_import(tmp_path):
    result = settings_process(tmp_path, "DJANGO_SETTINGS_MODULE=config.settings.test\n")
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["NAME"] == ":memory:"


@pytest.mark.parametrize("required", [False, True])
def test_production_requires_complete_postgres_configuration(tmp_path, required):
    env = {
        "DJANGO_SETTINGS_MODULE": "config.settings.production",
        "DJANGO_SECRET_KEY": "test-only-long-key-" * 4,
        "DJANGO_ALLOWED_HOSTS": "api.example.test",
    }
    if required:
        env.update(PG)
    result = settings_process(tmp_path, **env)
    if required:
        assert result.returncode == 0, result.stderr
        assert json.loads(result.stdout)["ENGINE"] == "django.db.backends.postgresql"
    else:
        assert result.returncode != 0
        assert "Missing PostgreSQL configuration" in result.stderr


def test_postgres_test_mode_cannot_silently_run_sqlite(tmp_path):
    result = settings_process(
        tmp_path, DJANGO_SETTINGS_MODULE="config.settings.test", TEST_POSTGRES="1"
    )
    assert result.returncode != 0
    assert "Missing PostgreSQL configuration" in result.stderr
