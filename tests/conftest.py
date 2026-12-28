from __future__ import annotations

import os
import shutil
from pathlib import Path

import pytest

from app.config import Settings

REPO_ROOT = Path(__file__).resolve().parents[1]
KNOWLEDGE_DIR = REPO_ROOT / "knowledge"
STATIC_DIR = REPO_ROOT / "app" / "static"


@pytest.fixture(autouse=True)
def isolate_settings_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    setting_names = {name.upper() for name in Settings.model_fields}
    for key in list(os.environ):
        if key.upper() in setting_names:
            monkeypatch.delenv(key, raising=False)


@pytest.fixture
def knowledge_copy(tmp_path: Path) -> Path:
    target = tmp_path / "knowledge"
    shutil.copytree(KNOWLEDGE_DIR, target)
    return target


@pytest.fixture
def knowledge_dir() -> Path:
    return KNOWLEDGE_DIR
