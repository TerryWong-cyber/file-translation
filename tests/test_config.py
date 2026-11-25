from pathlib import Path

import pytest

from file_translation.infrastructure import config


def test_checkout_env_loads_outside_working_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "project"
    root.mkdir()
    (root / ".env").write_text("FILE_TRANSLATION_PORT=9123\n", encoding="utf-8")
    monkeypatch.setattr(
        config, "__file__", str(root / "src/file_translation/infrastructure/config.py")
    )
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("FILE_TRANSLATION_PORT", raising=False)

    config.load_environment()

    assert config.Settings().port == 9123


def test_installed_env_preserves_system_overrides(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        config,
        "__file__",
        str(tmp_path / "site-packages/file_translation/infrastructure/config.py"),
    )
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".env").write_text(
        "FILE_TRANSLATION_PORT=9123\nFILE_TRANSLATION_HOST=127.0.0.2\n", encoding="utf-8"
    )
    monkeypatch.setenv("FILE_TRANSLATION_PORT", "9456")
    monkeypatch.delenv("FILE_TRANSLATION_HOST", raising=False)

    config.load_environment()

    assert config.Settings().port == 9456
    assert config.Settings().host == "127.0.0.2"
