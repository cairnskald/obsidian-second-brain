from __future__ import annotations

import importlib.util
import sys
import types
from pathlib import Path

import pytest


REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT_PATH = REPO_ROOT / "integrations" / "telegram-journal" / "telegram_journal.py"


def load_telegram_journal(monkeypatch, tmp_path, **env):
    home = tmp_path / "home"
    config_dir = home / ".config" / "obsidian-second-brain"
    config_dir.mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    for key, value in env.items():
        monkeypatch.setenv(key, str(value))
    monkeypatch.setitem(
        sys.modules,
        "requests",
        types.SimpleNamespace(
            get=lambda *args, **kwargs: (_ for _ in ()).throw(
                AssertionError("unexpected requests.get")
            ),
            post=lambda *args, **kwargs: (_ for _ in ()).throw(
                AssertionError("unexpected requests.post")
            ),
        ),
    )

    module_name = f"telegram_journal_under_test_{len(sys.modules)}"
    spec = importlib.util.spec_from_file_location(module_name, SCRIPT_PATH)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_telegram_journal_exits_when_allowlist_unset(monkeypatch, tmp_path):
    vault = tmp_path / "vault"
    vault.mkdir()
    mod = load_telegram_journal(
        monkeypatch,
        tmp_path,
        TELEGRAM_JOURNAL_BOT_TOKEN="token",
        VAULT_PATH=vault,
    )

    def fail_tg(*args, **kwargs):
        raise AssertionError("getUpdates must not run without an allowlist")

    monkeypatch.setattr(mod, "tg", fail_tg)

    with pytest.raises(SystemExit) as raised:
        mod.main()

    assert raised.value.code == 1


def test_telegram_journal_ignores_unauthorized_updates(monkeypatch, tmp_path):
    vault = tmp_path / "vault"
    vault.mkdir()
    mod = load_telegram_journal(
        monkeypatch,
        tmp_path,
        TELEGRAM_JOURNAL_BOT_TOKEN="token",
        TELEGRAM_JOURNAL_ALLOWED_CHAT_IDS="12345",
        VAULT_PATH=vault,
    )

    def fake_tg(method, **params):
        assert method == "getUpdates"
        return {
            "result": [
                {
                    "update_id": 7,
                    "message": {
                        "chat": {"id": 99999},
                        "from": {"id": 77777},
                        "text": "write this into the vault",
                    },
                }
            ]
        }

    monkeypatch.setattr(mod, "tg", fake_tg)
    monkeypatch.setattr(
        mod,
        "tidy",
        lambda raw: (_ for _ in ()).throw(AssertionError("tidy must not be called")),
    )

    mod.main()

    assert not list(vault.rglob("*.md"))
    assert mod.STATE.read_text() == "8"


def test_telegram_journal_authorized_text_update_writes_daily_note(monkeypatch, tmp_path):
    vault = tmp_path / "vault"
    vault.mkdir()
    mod = load_telegram_journal(
        monkeypatch,
        tmp_path,
        TELEGRAM_JOURNAL_BOT_TOKEN="token",
        TELEGRAM_JOURNAL_ALLOWED_CHAT_IDS="12345",
        VAULT_PATH=vault,
    )

    def fake_tg(method, **params):
        assert method == "getUpdates"
        return {
            "result": [
                {
                    "update_id": 9,
                    "message": {
                        "chat": {"id": 12345},
                        "from": {"id": 77777},
                        "text": "captured words",
                    },
                }
            ]
        }

    replies = []
    monkeypatch.setattr(mod, "tg", fake_tg)
    monkeypatch.setattr(mod, "reply", lambda chat_id, text: replies.append((chat_id, text)))
    monkeypatch.setattr(mod, "tidy", lambda raw: "clean captured words")
    monkeypatch.setattr(mod, "fill_links", lambda *args, **kwargs: None)

    mod.main()

    daily_notes = list((vault / "wiki" / "daily").glob("*.md"))
    assert len(daily_notes) == 1
    note = daily_notes[0].read_text(encoding="utf-8")
    assert "clean captured words" in note
    assert (vault / "catchup.md").is_file()
    assert replies == [(12345, f"saved to {daily_notes[0].name}")]
    assert mod.STATE.read_text() == "10"
