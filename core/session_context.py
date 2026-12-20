"""
Session and device context management for strict per-device isolation.
"""
import os
import secrets
from typing import Optional
import gradio as gr
from config import OUTPUT_DIR
from utils.logger import get_logger

logger = get_logger("SessionContext")

_SECRET_ENV_VAR = "WEBUI_DEVICE_STORAGE_SECRET"
_SECRET_FILE = os.path.join(OUTPUT_DIR, ".device_storage_secret")


def load_or_create_device_storage_secret(
    secret_file: Optional[str] = None,
    env_var: str = _SECRET_ENV_VAR,
) -> str:
    """Loads BrowserState secret from env var or a local persisted key file.
    Generates a high-entropy random secret on first launch so no hardcoded secret
    ever lives in source control while keeping browser state persistent across restarts."""
    env_val = (os.environ.get(env_var) or "").strip()
    if env_val:
        return env_val

    path = secret_file or _SECRET_FILE
    try:
        if os.path.isfile(path):
            with open(path, "r", encoding="utf-8") as f:
                stored = f.read().strip()
            if stored:
                return stored
    except Exception as e:
        logger.warning("Failed to read device storage secret from %s: %s", path, e)

    new_secret = secrets.token_urlsafe(32)
    try:
        parent = os.path.dirname(os.path.abspath(path))
        if parent:
            os.makedirs(parent, exist_ok=True)
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
        try:
            fd = os.open(path, flags, 0o600)
        except FileExistsError:
            with open(path, "r", encoding="utf-8") as f:
                existing = f.read().strip()
            if existing:
                return existing
            with open(path, "w", encoding="utf-8") as f:
                f.write(new_secret)
            try:
                os.chmod(path, 0o600)
            except OSError:
                pass
            return new_secret
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(new_secret)
    except Exception as e:
        logger.warning("Failed to persist device storage secret to %s: %s", path, e)
    return new_secret


DEVICE_STORAGE_SECRET = load_or_create_device_storage_secret()


class SessionContext:
    """Encapsulates persistent browser-stored device ID and active task ID."""

    def __init__(self):
        self.device_id_state: Optional[gr.BrowserState] = None
        self.session_task_state: Optional[gr.BrowserState] = None

    def render(self) -> "SessionContext":
        self.device_id_state = gr.BrowserState(
            default_value="",
            storage_key="minimax_device_id",
            secret=DEVICE_STORAGE_SECRET,
        )
        self.session_task_state = gr.BrowserState(
            default_value="",
            storage_key="minimax_active_task_id",
            secret=DEVICE_STORAGE_SECRET,
        )
        return self

    @staticmethod
    def ensure_device_id(device_id: Optional[str]) -> str:
        """Guarantees a non-empty device ID string with dev_ prefix."""
        if not device_id or not str(device_id).strip():
            return f"dev_{secrets.token_hex(8)}"
        val = str(device_id).strip()
        if not val.startswith("dev_"):
            return f"dev_{val}"
        return val
