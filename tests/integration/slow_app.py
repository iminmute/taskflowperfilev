"""Приложение с медленным маршрутом — для проверки graceful shutdown (NFR-07)."""

import asyncio

from taskflow.main import create_app

app = create_app()


@app.get("/api/v1/__test__/slow")
async def slow() -> dict[str, str]:
    await asyncio.sleep(2)
    return {"status": "finished"}
