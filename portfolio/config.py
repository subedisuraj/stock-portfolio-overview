"""Settings from .env and the environment. Keys never leave this process."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from dotenv import dotenv_values, load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[1]
ENV_FILE = PROJECT_ROOT / ".env"
# Decides which day an evening trade belongs to. Read here because other modules need it as they load.
TIMEZONE = os.environ.get("TIMEZONE") or dotenv_values(ENV_FILE).get("TIMEZONE") or "America/Chicago"


def _default_data_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / ".local" / "share")
    return Path(base) / "PortfolioApp"


@dataclass(frozen=True)
class Settings:
    snaptrade_client_id: str
    snaptrade_consumer_key: str
    db_path: Path
    backup_dir: Path
    history_start: date
    log_dir: Path
    finnhub_api_key: str = ""
    tiingo_api_key: str = ""
    app_password: str = field(default="", repr=False)
    phone_host: str = ""             # this PC's Tailscale name. Only used together with a password
    backup_copy_dir: Path | None = None      # a folder that Google Drive keeps in the cloud
    claude_reads: bool = False       # uses this PC's own Claude Code sign-in
    ntfy_topic: str = field(default="", repr=False)
    ntfy_server: str = "https://ntfy.sh"

    @property
    def has_snaptrade_keys(self) -> bool:
        return bool(self.snaptrade_client_id and self.snaptrade_consumer_key)


def load_settings(env_file: Path | None = None) -> Settings:
    load_dotenv(env_file or ENV_FILE, override=False)
    data_dir = _default_data_dir()
    db_path = Path(os.environ.get("DB_PATH") or data_dir / "portfolio.db")
    backup_dir = Path(os.environ.get("BACKUP_DIR") or data_dir / "backups")
    history_start = date.fromisoformat(os.environ.get("HISTORY_START", "2015-01-01"))
    return Settings(
        snaptrade_client_id=os.environ.get("SNAPTRADE_CLIENT_ID", "").strip(),
        snaptrade_consumer_key=os.environ.get("SNAPTRADE_CONSUMER_KEY", "").strip(),
        db_path=db_path,
        backup_dir=backup_dir,
        history_start=history_start,
        log_dir=db_path.parent / "logs",
        finnhub_api_key=os.environ.get("FINNHUB_API_KEY", "").strip(),
        tiingo_api_key=os.environ.get("TIINGO_API_KEY", "").strip(),
        app_password=os.environ.get("APP_PASSWORD", "").strip(),
        phone_host=os.environ.get("PHONE_HOST", "").strip().lower(),
        backup_copy_dir=Path(copy_dir) if (copy_dir := os.environ.get("BACKUP_COPY_DIR", "").strip().strip('"')) else None,
        claude_reads=os.environ.get("CLAUDE_READS", "").strip().lower() in ("yes", "true", "on", "1"),
        ntfy_topic=os.environ.get("NTFY_TOPIC", "").strip(),
        ntfy_server=os.environ.get("NTFY_SERVER", "").strip() or "https://ntfy.sh",
    )


def missing_keys_message() -> str:
    return (
        f"SnapTrade keys are missing. Open {ENV_FILE} and fill in "
        "SNAPTRADE_CLIENT_ID and SNAPTRADE_CONSUMER_KEY (from "
        "https://dashboard.snaptrade.com/api-key), then run again."
    )
