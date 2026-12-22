"""Runtime settings, read from environment variables only.

Twelve-factor style: the same image runs on a laptop, a VM or a hosted product,
and only the environment changes. Nothing personal is hard-coded here.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def _truthy(value: str | None, default: bool) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    profile_dir: Path
    database_url: str
    tenant_id: str
    auto_migrate: bool

    @classmethod
    def from_env(cls, env: dict[str, str] | None = None) -> Settings:
        env = dict(os.environ) if env is None else env
        data_dir = Path(env.get("JOBINTEL_DATA_DIR", "data")).resolve()
        profile_dir = Path(env.get("JOBINTEL_PROFILE_DIR", "profile")).resolve()
        database_url = env.get("DATABASE_URL") or f"sqlite:///{(data_dir / 'jobintel.db').as_posix()}"
        return cls(
            data_dir=data_dir,
            profile_dir=profile_dir,
            database_url=database_url,
            tenant_id=env.get("JOBINTEL_TENANT", "local"),
            auto_migrate=_truthy(env.get("JOBINTEL_AUTO_MIGRATE"), default=True),
        )

    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")
