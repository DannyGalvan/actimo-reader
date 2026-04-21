"""
runner.py — Ciclo completo: login -> verificar noticias -> leer si es necesario.
Escribe el resultado en session/last_run.json para historial.
"""

import asyncio
import json
import os
from datetime import datetime

from playwright.async_api import async_playwright

from bot.auth import ensure_logged_in
from bot.config import load_config
from bot.logger import get_logger
from bot.news import check_and_read_news

logger = get_logger("runner")

STATUS_FILE = os.path.join(os.path.dirname(__file__), "..", "session", "last_run.json")


def _write_status(status: dict) -> None:
    os.makedirs(os.path.dirname(STATUS_FILE), exist_ok=True)
    with open(STATUS_FILE, "w", encoding="utf-8") as f:
        json.dump(status, f, indent=2, ensure_ascii=False)


async def run_once() -> dict:
    config = load_config()
    started_at = datetime.now().isoformat()
    logger.info("=" * 50)
    logger.info(f"Ejecucion iniciada: {started_at}")

    status = {
        "state": "unknown",
        "started_at": started_at,
        "finished_at": None,
        "articles_read": 0,
        "already_complete": False,
        "error": None,
    }

    try:
        async with async_playwright() as pw:
            browser = await pw.chromium.launch(
                headless=config.get("headless", True),
                args=["--no-sandbox", "--disable-dev-shm-usage"],
            )
            ctx    = await ensure_logged_in(browser, config)
            result = await check_and_read_news(ctx, config)
            await browser.close()

        status.update({
            "state": "success",
            "articles_read": result.get("articles_read", 0),
            "already_complete": result.get("already_complete", False),
            "errors_in_run": result.get("errors", 0),
        })
        logger.info(
            f"Ejecucion exitosa — articulos leidos: {status['articles_read']}, "
            f"ya completo: {status['already_complete']}"
        )

    except Exception as exc:
        status["state"] = "error"
        status["error"] = str(exc)
        logger.error(f"Ejecucion fallo: {exc}", exc_info=True)

    status["finished_at"] = datetime.now().isoformat()
    _write_status(status)
    logger.info("=" * 50)
    return status


def run_once_sync() -> dict:
    """Wrapper sincrono para el scheduler."""
    return asyncio.run(run_once())
