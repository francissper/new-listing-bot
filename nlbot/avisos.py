"""Avisos: registro en consola/log, notificación de macOS y, opcional, push al celular con ntfy."""
import logging
import subprocess
import sys
import urllib.request

log = logging.getLogger("nlbot")


class Avisos:
    def __init__(self, cfg):
        self.mac = cfg.get("avisos", {}).get("mac", True)
        self.ntfy_tema = cfg.get("avisos", {}).get("ntfy_tema") or None
        self.ntfy_servidor = cfg.get("avisos", {}).get("ntfy_servidor", "https://ntfy.sh")
        self.enviados = []  # para pruebas

    def enviar(self, titulo, mensaje, urgente=False):
        log.info("AVISO | %s | %s", titulo, mensaje)
        self.enviados.append((titulo, mensaje))
        if self.mac and sys.platform == "darwin":
            try:
                t = titulo.replace('"', "'")
                m = mensaje.replace('"', "'")
                subprocess.run(
                    ["osascript", "-e", f'display notification "{m}" with title "{t}" sound name "Glass"'],
                    timeout=10, check=False,
                )
            except Exception as e:
                log.warning("No se pudo mostrar la notificación de macOS: %s", e)
        if self.ntfy_tema:
            try:
                req = urllib.request.Request(
                    f"{self.ntfy_servidor}/{self.ntfy_tema}",
                    data=mensaje.encode("utf-8"),
                    headers={"Title": titulo.encode("utf-8"), "Priority": "high" if urgente else "default"},
                    method="POST",
                )
                urllib.request.urlopen(req, timeout=10).read()
            except Exception as e:
                log.warning("No se pudo enviar el aviso al celular (ntfy): %s", e)
