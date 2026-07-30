from datetime import datetime

from devboss.config import DevbossConfig
from devboss.orchestrator import _create_unique_run_dir, _load_task_config, _run_identity


def test_run_identity_uses_timestamp_and_safe_slug():
    now = datetime(2026, 7, 10, 9, 30)

    identity = _run_identity("Sistema login!!!", now=now)

    assert identity.timestamp == "2026-07-10_0930"
    assert identity.slug == "sistema-login"
    assert identity.run_id == "2026-07-10_0930_sistema-login"


def test_run_identity_falls_back_to_task_slug_when_text_has_no_slug():
    now = datetime(2026, 7, 10, 9, 30)

    identity = _run_identity("!!!", now=now)

    assert identity.slug == "task"
    assert identity.run_id == "2026-07-10_0930_task"


def test_create_unique_run_dir_adds_suffix_when_needed(tmp_path):
    existing = tmp_path / "run-1"
    existing.mkdir()

    run_dir = _create_unique_run_dir(tmp_path, "run-1")

    assert run_dir == tmp_path / "run-1-1"
    assert run_dir.is_dir()


def test_load_task_config_uses_supplied_config_and_applies_cycle_override(tmp_path):
    config = DevbossConfig()

    loaded_config, base_dir = _load_task_config(tmp_path, config=config, max_cycles=5)

    assert loaded_config is config
    assert base_dir == tmp_path
    assert loaded_config.safety.max_cycles == 5
