from jarvis.core.config import Settings


def test_default_settings(monkeypatch):
    for name in [
        "MODE",
        "STARTING_BANKROLL",
        "TARGET_BANKROLL",
        "RISK_PER_TRADE",
        "MAX_DAILY_LOSS",
        "MAX_DRAWDOWN",
        "MAX_OPEN_EXPOSURE",
    ]:
        monkeypatch.delenv(name, raising=False)

    settings = Settings.from_environment()

    assert settings.mode == "PAPER"
    assert settings.starting_bankroll == 1.0
    assert settings.target_bankroll == 3300000.0


def test_suite_never_loads_the_servers_env_file(tmp_path, monkeypatch):
    """A configured server's .env must not leak into the tests (it once failed 41)."""
    import importlib
    import dotenv
    import jarvis.app.config as app_config

    calls = []
    monkeypatch.setattr(dotenv, "load_dotenv", lambda *a, **k: calls.append(1))
    importlib.reload(app_config)
    assert calls == []

    monkeypatch.setenv("JARVIS_SKIP_DOTENV", "")
    importlib.reload(app_config)
    assert calls == [1]
