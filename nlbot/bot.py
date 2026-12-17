"""Bucle principal del bot observador (fase 1: operaciones en papel)."""
import json
import logging
import os
import subprocess
import sys
import time

from . import estrategia as E
from .papel import OperacionPapel

log = logging.getLogger("nlbot")

MIN = 60_000


class Despertador:
    """Mantiene la Mac despierta (caffeinate) mientras haya un lote en curso."""

    def __init__(self):
        self.proc = None
        self.hasta_ms = 0

    def mantener_hasta(self, hasta_ms, ahora_ms):
        if hasta_ms <= self.hasta_ms and self.proc and self.proc.poll() is None:
            return
        segundos = max(60, int((hasta_ms - ahora_ms) / 1000))
        self.hasta_ms = hasta_ms
        if sys.platform != "darwin":
            log.info("(no es macOS) se mantendría despierta %d s", segundos)
            return
        try:
            if self.proc and self.proc.poll() is None:
                self.proc.terminate()
            self.proc = subprocess.Popen(["caffeinate", "-i", "-s", "-t", str(segundos)])
            log.info("Mac despierta con caffeinate por %d min", segundos // 60)
        except Exception as e:
            log.warning("No se pudo iniciar caffeinate: %s", e)


class Bot:
    def __init__(self, cfg, api, avisos, registro, estado_path, reloj=E.ahora_ms, despertador=None):
        self.cfg = cfg
        self.api = api
        self.avisos = avisos
        self.registro = registro
        self.estado_path = estado_path
        self.reloj = reloj
        self.despertador = despertador or Despertador()
        self.estado = self._cargar()

    # --- estado persistente ---------------------------------------------
    def _cargar(self):
        base = {
            "contratos": {},      # symbol -> {symbol, onboard_ms, tipo}
            "avisados": [],       # ids de lote con aviso previo enviado
            "lotes_operados": [], # ids de lote donde ya se abrió una operación
            "evaluados": {},      # symbol -> resultado de la evaluación
            "pendientes": {},     # symbol -> decisión tomada, esperando precio de entrada
            "abiertas": [],       # operaciones en papel abiertas
            "cuenta_usd": self.cfg["cuenta_inicial_usd"],
            "ultimo_refresco_ms": 0,
        }
        if os.path.exists(self.estado_path):
            with open(self.estado_path, encoding="utf-8") as f:
                base.update(json.load(f))
        return base

    def guardar(self):
        tmp = self.estado_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.estado, f, ensure_ascii=False, indent=1)
        os.replace(tmp, self.estado_path)

    # --- pasos ------------------------------------------------------------
    def refrescar(self, ahora):
        info = self.api.exchange_info()
        nuevos = E.contratos_programados(info, ahora - 6 * 60 * MIN, self.cfg)
        for c in nuevos:
            if c["symbol"] not in self.estado["contratos"]:
                log.info("Contrato programado: %s (%s) abre %s", c["symbol"], c["tipo"], E.hora_lima(c["onboard_ms"]))
            self.estado["contratos"][c["symbol"]] = c
        # olvidar contratos viejos ya procesados
        limite = ahora - 24 * 60 * MIN
        self.estado["contratos"] = {s: c for s, c in self.estado["contratos"].items() if c["onboard_ms"] >= limite}
        self.estado["ultimo_refresco_ms"] = ahora

    def lotes(self):
        return E.agrupar_lotes(list(self.estado["contratos"].values()), self.cfg["separacion_lote_min"])

    def tick(self):
        ahora = self.reloj()
        if ahora - self.estado["ultimo_refresco_ms"] >= self.cfg["refresco_min"] * MIN:
            try:
                self.refrescar(ahora)
            except Exception as e:
                log.warning("No se pudo leer la lista de contratos: %s", e)
        for lote in self.lotes():
            self._procesar_lote(lote, ahora)
        self._seguir_abiertas(ahora)
        self.guardar()

    def hay_actividad(self, ahora):
        """True si hay un lote cerca (o en curso) u operaciones abiertas: el bucle va rápido."""
        if self.estado["abiertas"] or self.estado["pendientes"]:
            return True
        for c in self.estado["contratos"].values():
            if c["onboard_ms"] - (self.cfg.get("despierta_antes_min", 45) + 5) * MIN <= ahora <= c["onboard_ms"] + 15 * MIN:
                return True
        return False

    # --- lotes ------------------------------------------------------------
    def _procesar_lote(self, lote, ahora):
        lid = E.id_lote(lote)
        primero, ultimo = lote[0], lote[-1]
        previo = self.cfg["aviso_previo_min"] * MIN
        if ahora >= primero["onboard_ms"] - previo and lid not in self.estado["avisados"] and ahora < ultimo["onboard_ms"] + 10 * MIN:
            self.estado["avisados"].append(lid)
            lista = ", ".join(f"{c['symbol'].replace('USDT', '')} {E.hora_lima(c['onboard_ms'], '%H:%M')}" for c in lote)
            abierta = E.bolsa_eeuu_abierta(primero["onboard_ms"])
            extra = " ⚠️ Bolsa de EE.UU. abierta: NO operar." if abierta and self.cfg.get("filtro_bolsa_eeuu", True) else ""
            self.avisos.enviar(
                f"⏰ Lote a las {E.hora_lima(primero['onboard_ms'], '%H:%M')}",
                f"Abren: {lista}. Al minuto 1 mido la prima.{extra}",
            )
        despierta = self.cfg.get("despierta_antes_min", 45) * MIN
        if ahora >= primero["onboard_ms"] - despierta:
            fin = ultimo["onboard_ms"] + (self.cfg["minutos_salida"] + 15) * MIN
            if ahora < fin:
                self.despertador.mantener_hasta(fin, ahora)

        for c in lote:
            s = c["symbol"]
            if s in self.estado["pendientes"]:
                self._abrir_si_listo(s, lid, ahora)
                continue
            if s in self.estado["evaluados"]:
                continue
            if ahora < c["onboard_ms"] + 60_000:
                break  # aún no llega su minuto 1 (y los siguientes abren después)
            if not self._evaluar(c, lid, ahora):
                break  # esperando datos de este símbolo

    def _evaluar(self, c, lid, ahora):
        """Mide la prima al minuto 1. Devuelve False si todavía hay que esperar."""
        s = c["symbol"]
        ft = self.api.first_trade(s)
        if ft is None:
            if ahora > c["onboard_ms"] + 10 * MIN:
                self._observar(c, lid, None, None, None, None, None, "sin trades", "no hubo trades en 10 minutos")
            return False if ahora <= c["onboard_ms"] + 10 * MIN else True
        t1 = ft["t"] + 60_000
        if ahora < t1:
            return False
        if ahora > t1 + 20_000:
            # el bot llegó tarde (Mac dormida, corte de red): no se opera con datos viejos
            self._observar(c, lid, ft, None, None, None, t1, "no evaluado", "el bot llegó tarde al minuto 1")
            return True
        trades = self.api.agg_trades(s, start_ms=t1 - 5_000, end_ms=t1)
        precio = E.vwap(trades)
        if not precio:
            # sin trades en los últimos 5 s: último precio antes del minuto 1
            # (nunca el primer trade, que trae la prima inflada de la apertura)
            previos = self.api.agg_trades(s, start_ms=max(ft["t"], t1 - 60_000), end_ms=t1)
            precio = previos[-1]["p"] if previos else ft["p"]
        _, index = self.api.premium_index(s)
        prima = E.prima_pct(precio, index)
        operar, motivo = E.decidir(prima, t1, self.cfg)
        if operar and lid in self.estado["lotes_operados"]:
            operar, motivo = False, motivo + " (ya hay una operación en este lote)"
        if operar:
            self.estado["lotes_operados"].append(lid)
            self.estado["pendientes"][s] = {"t1": t1, "index": index, "prima": prima, "precio_min1": precio, "lote": lid}
            self._observar(c, lid, ft, precio, index, prima, t1, "operar", motivo)
            margen, posicion = E.tamano(self.estado["cuenta_usd"], self.cfg)
            stop = precio * (1 + self.cfg["stop_pct"] / 100)
            salida = E.hora_lima(t1 + self.cfg["minutos_salida"] * MIN, "%H:%M")
            self.avisos.enviar(
                f"🚨 Señal {s.replace('USDT', '')}: prima {prima:.2f} %",
                f"Corto a mercado ~{precio:g}. Stop {stop:g} (+{self.cfg['stop_pct']} %). Salida {salida}. "
                f"Tamaño: margen ${margen:,.0f} a {self.cfg['apalancamiento']}x (posición ${posicion:,.0f}).",
                urgente=True,
            )
        else:
            self._observar(c, lid, ft, precio, index, prima, t1, "no operar", motivo)
            self.avisos.enviar(f"Sin señal en {s.replace('USDT', '')}", motivo)
        return True

    def _abrir_si_listo(self, s, lid, ahora):
        p = self.estado["pendientes"][s]
        t1 = p["t1"]
        if ahora < t1 + 3_000:
            return
        trades = self.api.agg_trades(s, start_ms=t1, end_ms=t1 + 3_000)
        entrada = E.vwap(trades) or p["precio_min1"]
        margen, posicion = E.tamano(self.estado["cuenta_usd"], self.cfg)
        op = OperacionPapel(s, lid, t1 + 3_000, entrada, p["index"], p["prima"], self.cfg,
                            self.estado["cuenta_usd"], margen, posicion)
        self.estado["abiertas"].append(op.a_dict())
        del self.estado["pendientes"][s]
        log.info("Operación en papel abierta: %s entrada %s", s, entrada)

    def _observar(self, c, lid, ft, precio, index, prima, t1, decision, motivo):
        self.estado["evaluados"][c["symbol"]] = {"decision": decision, "motivo": motivo,
                                                 "prima": round(prima, 3) if prima is not None else None}
        prima_ft = E.prima_pct(ft["p"], index) if ft and index else None
        self.registro.observacion({
            "lote": lid,
            "simbolo": c["symbol"],
            "tipo": c["tipo"],
            "apertura_lima": E.hora_lima(c["onboard_ms"]),
            "primer_trade_lima": E.hora_lima(ft["t"]) if ft else "",
            "prima_primer_trade_pct": f"{prima_ft:.3f}" if prima_ft is not None else "",
            "minuto1_lima": E.hora_lima(t1) if t1 else "",
            "precio_min1": f"{precio:g}" if precio else "",
            "index_min1": f"{index:g}" if index else "",
            "prima_min1_pct": f"{prima:.3f}" if prima is not None else "",
            "bolsa_eeuu_abierta": "sí" if E.bolsa_eeuu_abierta(c["onboard_ms"]) else "no",
            "decision": decision,
            "motivo": motivo,
        })

    # --- operaciones abiertas ---------------------------------------------
    def _seguir_abiertas(self, ahora):
        quedan = []
        for d in self.estado["abiertas"]:
            op = OperacionPapel.desde_dict(d)
            desde = op.ultimo_ms + 1
            hasta = min(ahora, op.salida_objetivo_ms)
            trades = []
            if hasta > desde:
                try:
                    trades = self._trades_rango(op.symbol, desde, hasta)
                except Exception as e:
                    log.warning("No se pudieron leer trades de %s: %s", op.symbol, e)
            if op.actualizar(trades, ahora):
                self._cerrar(op)
            else:
                quedan.append(op.a_dict())
        self.estado["abiertas"] = quedan

    def _trades_rango(self, symbol, desde, hasta):
        """Todos los trades entre desde y hasta, en ventanas de < 1 hora y paginando de a 1000."""
        salida = []
        inicio = desde
        while inicio <= hasta:
            fin = min(hasta, inicio + 59 * MIN)
            lote = self.api.agg_trades(symbol, start_ms=inicio, end_ms=fin)
            salida.extend(lote)
            if len(lote) >= 1000:
                inicio = lote[-1]["t"] + 1
            else:
                inicio = fin + 1
        return salida

    def _cerrar(self, op):
        self.estado["cuenta_usd"] += op.resultado_usd
        fila = {
            "lote": op.lote, "simbolo": op.symbol, "modo": self.cfg["modo"],
            "entrada_lima": E.hora_lima(op.entrada_ms), "entrada_precio": f"{op.entrada_precio:g}",
            "index": f"{op.index:g}", "prima_pct": f"{op.prima:.3f}", "stop_precio": f"{op.stop_precio:g}",
            "salida_lima": E.hora_lima(op.salida_ms), "salida_precio": f"{op.salida_precio:g}",
            "motivo_salida": op.motivo_salida, "resultado_pct": f"{op.resultado_pct:.3f}",
            "peor_en_contra_pct": f"{op.peor_en_contra_pct:.3f}", "cuenta_usd": f"{op.cuenta_usd:.2f}",
            "margen_usd": f"{op.margen:.2f}", "apalancamiento": op.apalancamiento,
            "posicion_usd": f"{op.posicion:.2f}", "resultado_usd": f"{op.resultado_usd:.2f}",
        }
        self.registro.operacion(fila)
        self.avisos.enviar(
            f"Cerrada {op.symbol.replace('USDT', '')} ({op.motivo_salida})",
            f"Resultado {op.resultado_pct:+.2f} % → {op.resultado_usd:+,.2f} USD en papel. "
            f"Cuenta en papel: ${self.estado['cuenta_usd']:,.2f}.",
        )
        self.registro.subir(f"registro: {op.symbol} {op.resultado_pct:+.2f}%")

    # --- bucle --------------------------------------------------------------
    def correr(self, una_vez=False):
        log.info("Bot iniciado (modo %s). Cuenta en papel: $%.2f", self.cfg["modo"], self.estado["cuenta_usd"])
        while True:
            try:
                self.tick()
            except Exception as e:
                log.exception("Error en el ciclo: %s", e)
            if una_vez:
                return
            time.sleep(1 if self.hay_actividad(self.reloj()) else self.cfg["espera_inactivo_s"])
