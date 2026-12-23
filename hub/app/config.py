import os
import secrets
from pathlib import Path

HUB_ROOT = Path(__file__).resolve().parent.parent  # .../hub


def load_config() -> dict:
    data_dir = Path(os.environ.get("HSH_DATA_DIR", "/data"))
    data_dir.mkdir(parents=True, exist_ok=True)

    secret = os.environ.get("SECRET_KEY", "").strip()
    if not secret:
        key_file = data_dir / "secret_key"
        if not key_file.exists():
            key_file.write_text(secrets.token_hex(32))
        secret = key_file.read_text().strip()

    return {
        "SECRET_KEY": secret,
        "SESSION_COOKIE_SAMESITE": "Lax",
        "SESSION_COOKIE_HTTPONLY": True,
        "DATA_DIR": data_dir,
        "DB_PATH": data_dir / "hub.db",
        "MODULES_FILE": Path(os.environ.get("HSH_MODULES_FILE", HUB_ROOT / "config" / "modules.yaml")),
        "KIT_DIR": HUB_ROOT / "kit",
        "MIGRATIONS_DIR": HUB_ROOT / "migrations",
        "HOUSEHOLD_NAME": os.environ.get("HSH_HOUSEHOLD_NAME", "Our Home"),
        "ADMIN_SESSION_MINUTES": int(os.environ.get("HSH_ADMIN_SESSION_MINUTES", "10")),
        "REGISTRY_TTL_SECONDS": int(os.environ.get("HSH_REGISTRY_TTL_SECONDS", "10")),
        "MODULE_TIMEOUT_SECONDS": float(os.environ.get("HSH_MODULE_TIMEOUT_SECONDS", "2")),
        # Household default look for devices that haven't picked their own (picker on the dashboard).
        "DEFAULT_WALLPAPER": os.environ.get("HSH_WALLPAPER", "plain").strip() or "plain",
        "DEFAULT_PANEL_TRANSPARENCY": int(os.environ.get("HSH_PANEL_TRANSPARENCY", "40")),
    }
