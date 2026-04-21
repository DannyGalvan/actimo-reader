"""
main.py — Punto de entrada del Actimo Bot.

Uso:
  python main.py              Ejecuta UNA vez ahora mismo
  python main.py --schedule   Inicia el scheduler de intervalo (bloqueante)
  python main.py --clear      Borra la sesion guardada (fuerza re-login)
  python main.py --status     Muestra el resultado de la ultima ejecucion

Configurar el intervalo en config.json:
  "interval_minutes": 1       -> cada minuto
  "interval_minutes": 60      -> cada hora  (valor por defecto)
  "interval_minutes": 1440    -> cada 24 horas
"""

import argparse
import asyncio
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def cmd_run():
    from bot.runner import run_once
    print("\nEjecutando bot...\n")
    result = asyncio.run(run_once())
    print(f"\nResultado: {result['state'].upper()}")
    if result["state"] == "success":
        if result["already_complete"]:
            print("  Ya estabas al 100% — nada que leer.")
        else:
            print(f"  Articulos leidos: {result['articles_read']}")
    elif result["state"] == "error":
        print(f"  Error: {result['error']}")
    return 0 if result["state"] == "success" else 1


def cmd_schedule():
    from bot.config import load_config
    from bot.scheduler import start_scheduler, _parse_interval, _human_interval
    config = load_config()
    minutes = _parse_interval(config)
    print(f"\nScheduler activo — ejecutando cada {_human_interval(minutes)}")
    print("Presiona Ctrl+C para detener.\n")
    start_scheduler()


def cmd_clear():
    from bot.auth import clear_session
    clear_session()
    print("Sesion eliminada. El proximo run pedira login con OTP.")


def cmd_status():
    status_file = os.path.join(os.path.dirname(__file__), "session", "last_run.json")
    if not os.path.exists(status_file):
        print("Sin ejecuciones previas.")
        return
    with open(status_file, encoding="utf-8") as f:
        data = json.load(f)
    print(json.dumps(data, indent=2, ensure_ascii=False))


def main():
    parser = argparse.ArgumentParser(
        description="Actimo Bot — lector automatico de noticias",
        formatter_class=argparse.RawTextHelpFormatter,
    )
    parser.add_argument(
        "--schedule", action="store_true",
        help="Iniciar scheduler de intervalo (bloqueante, usa Ctrl+C para salir)\n"
             "Configura el intervalo con 'interval_minutes' en config.json (1-1440)"
    )
    parser.add_argument(
        "--clear", action="store_true",
        help="Borrar sesion guardada y forzar re-login en el proximo run"
    )
    parser.add_argument(
        "--status", action="store_true",
        help="Mostrar resultado de la ultima ejecucion"
    )
    args = parser.parse_args()

    if args.clear:
        cmd_clear()
    elif args.status:
        cmd_status()
    elif args.schedule:
        cmd_schedule()
    else:
        sys.exit(cmd_run())


if __name__ == "__main__":
    main()
