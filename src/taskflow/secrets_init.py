"""Генерация секретов для docker compose при первом запуске.

Создаёт в каталоге (docker volume) файлы db_password, jwt_secret, admin_password,
если их ещё нет. Существующие файлы не перезаписываются, поэтому секреты
сохраняются между перезапусками. Благодаря этому в репозитории нет ни одного секрета,
а `docker compose up` работает без ручной подготовки.

    python -m taskflow.secrets_init /secrets
"""

from __future__ import annotations

import os
import secrets
import sys
from pathlib import Path

SECRETS = {
    "db_password": lambda: secrets.token_urlsafe(24),
    "jwt_secret": lambda: secrets.token_urlsafe(48),
    "admin_password": lambda: secrets.token_urlsafe(12) + "A1",
}


def ensure_secrets(directory: Path) -> list[str]:
    directory.mkdir(parents=True, exist_ok=True)
    created = []
    for name, factory in SECRETS.items():
        path = directory / name
        if path.exists() and path.read_text().strip():
            continue
        path.write_text(factory())
        # Файлы читают контейнеры приложения и PostgreSQL под разными UID.
        os.chmod(path, 0o644)
        created.append(name)
    return created


def main() -> None:
    target = Path(sys.argv[1] if len(sys.argv) > 1 else "/secrets")
    created = ensure_secrets(target)
    print(f"secrets in {target}: created={created or 'none'}")


if __name__ == "__main__":
    main()
