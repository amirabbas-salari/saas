from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent


def load_environment(path=None):
    """Load only the project's .env, never overwrite deployment/CI environment values.

    Disable interpolation so credentials containing ${...} remain literal values.
    """
    load_dotenv(path if path is not None else BASE_DIR / ".env", override=False, interpolate=False)
