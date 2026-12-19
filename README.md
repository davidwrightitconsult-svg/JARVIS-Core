# FRIDAY Autonomous Trading Platform

Phase 0 Foundation Baseline

Private repositories:
- FRIDAY-Autonomous-Trading-Platform — code, documentation, Obsidian vault, tests, deployment
- FRIDAY-Trading-Data — historical/operational datasets and manifests

## Governance
Every phase requires explicit user sign-off before the next phase begins.

## Security
Never commit API keys, wallet private keys, passwords, tokens, or `.env` files.

## Tests

```bash
.venv/bin/python -m pytest -q
```

The suite never loads `.env`, so it gives the same result on a developer machine and on a
configured server. Tests that call the real Claude API are billed, so they are skipped unless
you opt in with `JARVIS_LIVE_TESTS=1`. They read the key from the environment or `.env`
(`jarvis/tests/live.py`).
