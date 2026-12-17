"""Reglas de la versión B de la estrategia de prima de lanzamiento.

Funciones puras (sin red) para poder probarlas.
"""
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

NY = ZoneInfo("America/New_York")
LIMA = ZoneInfo("America/Lima")

TIPOS_VALIDOS_EXACTOS = {"EQUITY", "COMMODITY"}


def tipo_valido(underlying_type):
    """Acciones y ETF (EE.UU. y Asia) y materias primas. No cripto, Pre-Market, Pre-IPO ni divisas."""
    if not underlying_type:
        return False
    return underlying_type in TIPOS_VALIDOS_EXACTOS or underlying_type.endswith("_EQUITY")


def contratos_programados(exchange_info, desde_ms, cfg):
    """Contratos TradFi válidos con apertura desde `desde_ms` (incluye los aún pendientes)."""
    excluidos = set(cfg.get("simbolos_excluidos", []))
    salida = []
    for s in exchange_info.get("symbols", []):
        if s.get("contractType") != "TRADIFI_PERPETUAL":
            continue
        if not tipo_valido(s.get("underlyingType")):
            continue
        if s.get("symbol") in excluidos:
            continue
        ob = int(s.get("onboardDate", 0))
        if ob < desde_ms:
            continue
        if s.get("status") not in ("PENDING_TRADING", "TRADING"):
            continue
        salida.append({"symbol": s["symbol"], "onboard_ms": ob, "tipo": s.get("underlyingType")})
    return sorted(salida, key=lambda x: x["onboard_ms"])


def agrupar_lotes(contratos, separacion_min=180):
    """Agrupa contratos que abren con menos de `separacion_min` minutos entre sí."""
    lotes = []
    for c in sorted(contratos, key=lambda x: x["onboard_ms"]):
        if lotes and c["onboard_ms"] - lotes[-1][-1]["onboard_ms"] <= separacion_min * 60_000:
            lotes[-1].append(c)
        else:
            lotes.append([c])
    return lotes


def id_lote(lote):
    primero = lote[0]
    return f"{datetime.fromtimestamp(primero['onboard_ms'] / 1000, LIMA):%Y-%m-%d_%H%M}_{primero['symbol']}"


def bolsa_eeuu_abierta(ts_ms):
    """True si a esa hora la bolsa de EE.UU. está en sesión regular (09:30–16:00 Nueva York, lun–vie).

    No considera feriados: en un feriado devuelve True y el bot no opera (conservador).
    """
    t = datetime.fromtimestamp(ts_ms / 1000, NY)
    if t.weekday() >= 5:
        return False
    minutos = t.hour * 60 + t.minute
    return 9 * 60 + 30 <= minutos < 16 * 60


def vwap(trades):
    q = sum(t["q"] for t in trades)
    if q <= 0:
        return None
    return sum(t["p"] * t["q"] for t in trades) / q


def prima_pct(precio, index):
    if not precio or not index:
        return None
    return (precio / index - 1) * 100


def decidir(prima, ts_ms, cfg):
    """Devuelve (operar: bool, motivo: str) según las reglas de la versión B."""
    if prima is None:
        return False, "sin datos de precio o Index"
    if prima > cfg["prima_anormal_pct"]:
        return False, f"prima anormal ({prima:.2f} %)"
    if prima < cfg["prima_minima_pct"]:
        return False, f"prima {prima:.2f} % < {cfg['prima_minima_pct']} %"
    if cfg.get("filtro_bolsa_eeuu", True) and bolsa_eeuu_abierta(ts_ms):
        return False, "bolsa de EE.UU. abierta"
    return True, f"señal: prima {prima:.2f} %"


def tamano(cuenta_usd, cfg):
    """Margen y posición según la etapa del plan escalonado."""
    etapa = str(cfg["etapa"])
    margen_pct = cfg["etapas"][etapa]["margen_pct"]
    apal = cfg["apalancamiento"]
    margen = cuenta_usd * margen_pct / 100
    return margen, margen * apal


def hora_lima(ts_ms, fmt="%Y-%m-%d %H:%M:%S"):
    return datetime.fromtimestamp(ts_ms / 1000, LIMA).strftime(fmt)


def ahora_ms():
    return int(datetime.now(timezone.utc).timestamp() * 1000)
