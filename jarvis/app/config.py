import os

from dotenv import load_dotenv

# The server's .env configures the running service. The test suite sets
# JARVIS_SKIP_DOTENV so its results don't depend on whichever server it runs on.
if os.environ.get("JARVIS_SKIP_DOTENV", "").strip().lower() not in ("1", "true", "yes"):
    load_dotenv()

from jarvis.core.config import *
