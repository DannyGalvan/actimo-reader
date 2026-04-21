"""
scheduler.py — Scheduler de intervalo configurable para el bot.

Ejecuta el bot repetidamente cada `interval_minutes` minutos.
El intervalo se configura en config.json y puede cambiarse en caliente
enviando SIGHUP (Linux) o simplemente reiniciando el proceso.

Rango soportado: 1 min – 1440 min (24 hrs).
"""

import datetime

from apscheduler.schedulers.blocking import BlockingScheduler
from apscheduler.triggers.interval import IntervalTrigger

from bot.config import load_config
from bot.logger import get_logger
from bot.runner import run_once_sync

logger = get_logger("scheduler")

_MIN_INTERVAL =    1   # minutos
_MAX_INTERVAL = 1440   # 24 horas en minutos


def _parse_interval(config: dict) -> int:
    """Lee interval_minutes del config y lo valida."""
    raw = config.get("interval_minutes", 60)
    try:
        minutes = int(raw)
    except (TypeError, ValueError):
        logger.warning(f"interval_minutes invalido ({raw!r}), usando 60 min.")
        minutes = 60

    if not (_MIN_INTERVAL <= minutes <= _MAX_INTERVAL):
        logger.warning(
            f"interval_minutes={minutes} fuera de rango [{_MIN_INTERVAL}-{_MAX_INTERVAL}], "
            f"usando 60 min."
        )
        minutes = 60

    return minutes


def _human_interval(minutes: int) -> str:
    if minutes < 60:
        return f"{minutes} min"
    hours = minutes / 60
    return f"{hours:g} hr{'s' if hours != 1 else ''}"


def start_scheduler() -> None:
    """
    Inicia el scheduler bloqueante.
    Ejecuta el bot inmediatamente y luego cada interval_minutes minutos.
    Esta funcion NO retorna hasta Ctrl+C / SIGTERM.
    """
    config = load_config()
    minutes = _parse_interval(config)

    scheduler = BlockingScheduler(timezone="America/Guatemala")
    scheduler.add_job(
        func=_safe_run,
        trigger=IntervalTrigger(
            minutes=minutes,
            timezone="America/Guatemala",
            # Ejecutar la primera vez de inmediato
            start_date=datetime.datetime.now(
                tz=datetime.timezone.utc
            ) - datetime.timedelta(seconds=1),
        ),
        id="interval_news_read",
        replace_existing=True,
        misfire_grace_time=minutes * 30,  # 50% del intervalo como gracia
    )

    label = _human_interval(minutes)
    logger.info(f"Scheduler iniciado — intervalo: cada {label}")
    logger.info("Presiona Ctrl+C para detener.")

    try:
        scheduler.start()
    except (KeyboardInterrupt, SystemExit):
        logger.info("Scheduler detenido.")


def _safe_run() -> None:
    try:
        run_once_sync()
    except Exception as exc:
        logger.error(f"Ejecucion programada fallo: {exc}", exc_info=True)
