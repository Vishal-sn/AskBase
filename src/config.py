from pathlib import Path
from dotenv import load_dotenv

SRC_DIR = Path(__file__).resolve().parent
ROOT_DIR = SRC_DIR.parent


def load_env():
    """Load environment variables from root .env and src/.env if present."""
    for env_path in (ROOT_DIR / ".env", SRC_DIR / ".env"):
        if env_path.exists():
            load_dotenv(dotenv_path=env_path)
