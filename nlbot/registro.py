"""Registro en CSV de observaciones y operaciones, y subida opcional a git."""
import csv
import logging
import os
import subprocess

log = logging.getLogger("nlbot")

COLUMNAS_OBS = [
    "lote", "simbolo", "tipo", "apertura_lima", "primer_trade_lima", "prima_primer_trade_pct",
    "minuto1_lima", "precio_min1", "index_min1", "prima_min1_pct", "bolsa_eeuu_abierta", "decision", "motivo",
]
COLUMNAS_OPS = [
    "lote", "simbolo", "modo", "entrada_lima", "entrada_precio", "index", "prima_pct", "stop_precio",
    "salida_lima", "salida_precio", "motivo_salida", "resultado_pct", "peor_en_contra_pct",
    "cuenta_usd", "margen_usd", "apalancamiento", "posicion_usd", "resultado_usd",
]


class Registro:
    def __init__(self, carpeta, subir_git=False, repo_dir=None):
        self.carpeta = carpeta
        self.subir_git = subir_git
        self.repo_dir = repo_dir
        os.makedirs(carpeta, exist_ok=True)
        self.obs_path = os.path.join(carpeta, "observaciones.csv")
        self.ops_path = os.path.join(carpeta, "operaciones.csv")

    def _agregar(self, path, columnas, fila):
        nuevo = not os.path.exists(path)
        with open(path, "a", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=columnas)
            if nuevo:
                w.writeheader()
            w.writerow({k: fila.get(k, "") for k in columnas})

    def observacion(self, fila):
        self._agregar(self.obs_path, COLUMNAS_OBS, fila)

    def operacion(self, fila):
        self._agregar(self.ops_path, COLUMNAS_OPS, fila)

    def subir(self, mensaje):
        if not self.subir_git or not self.repo_dir:
            return
        try:
            cmds = [
                ["git", "-C", self.repo_dir, "add", "registro"],
                ["git", "-C", self.repo_dir, "commit", "-m", mensaje],
                ["git", "-C", self.repo_dir, "pull", "--rebase", "--quiet"],
                ["git", "-C", self.repo_dir, "push", "--quiet"],
            ]
            for c in cmds:
                r = subprocess.run(c, capture_output=True, text=True, timeout=60)
                if r.returncode != 0 and c[3] != "commit":
                    log.warning("git %s falló: %s", c[3], r.stderr.strip())
                    return
        except Exception as e:
            log.warning("No se pudo subir el registro: %s", e)
