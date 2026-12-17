"""Uso: python3 -m nlbot [--config config.json] [--una-vez] [--probar-aviso] [--proximos]"""
import argparse
import json
import logging
import os
from logging.handlers import RotatingFileHandler

from . import estrategia as E
from .api import BinanceAPI
from .avisos import Avisos
from .bot import Bot
from .registro import Registro

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def cargar_config(path):
    with open(os.path.join(RAIZ, "config.example.json"), encoding="utf-8") as f:
        cfg = json.load(f)
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            cfg.update(json.load(f))
    if cfg.get("modo") != "papel":
        raise SystemExit("Esta versión del bot solo funciona en modo 'papel' (fase 1).")
    return cfg


def main():
    ap = argparse.ArgumentParser(description="Bot de la estrategia de prima de lanzamiento (versión B)")
    ap.add_argument("--config", default=os.path.join(RAIZ, "config.json"))
    ap.add_argument("--una-vez", action="store_true", help="un solo ciclo y salir")
    ap.add_argument("--probar-aviso", action="store_true", help="envía un aviso de prueba y sale")
    ap.add_argument("--proximos", action="store_true", help="muestra los contratos TradFi programados y sale")
    args = ap.parse_args()

    cfg = cargar_config(args.config)
    os.makedirs(os.path.join(RAIZ, "logs"), exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        handlers=[
            logging.StreamHandler(),
            RotatingFileHandler(os.path.join(RAIZ, "logs", "bot.log"), maxBytes=2_000_000, backupCount=5, encoding="utf-8"),
        ],
    )
    avisos = Avisos(cfg)
    if args.probar_aviso:
        avisos.enviar("Prueba del bot", "Si ves esto, los avisos funcionan.")
        return
    api = BinanceAPI()
    if args.proximos:
        ahora = E.ahora_ms()
        cs = E.contratos_programados(api.exchange_info(), ahora - 60 * 60_000, cfg)
        if not cs:
            print("No hay contratos TradFi programados.")
        for c in cs:
            abierta = "bolsa EE.UU. ABIERTA" if E.bolsa_eeuu_abierta(c["onboard_ms"]) else "bolsa EE.UU. cerrada"
            print(f"{c['symbol']:<16} {c['tipo']:<11} abre {E.hora_lima(c['onboard_ms'])} (hora Perú) · {abierta}")
        return
    registro = Registro(os.path.join(RAIZ, "registro"), subir_git=cfg.get("subir_registro_git", False), repo_dir=RAIZ)
    bot = Bot(cfg, api, avisos, registro, os.path.join(RAIZ, "estado.json"))
    bot.correr(una_vez=args.una_vez)


if __name__ == "__main__":
    main()
