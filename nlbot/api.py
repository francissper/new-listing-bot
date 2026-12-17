"""Acceso a la API pública de Binance Futures (USDⓈ-M).

Solo endpoints públicos: no usa claves ni puede operar.
"""
import json
import time
import urllib.parse
import urllib.request

BASE = "https://fapi.binance.com"
USER_AGENT = "new-listing-bot/1.0"


class BinanceError(Exception):
    pass


class BinanceAPI:
    def __init__(self, base=BASE, timeout=10, retries=3):
        self.base = base
        self.timeout = timeout
        self.retries = retries

    def _get(self, path, params=None):
        url = self.base + path
        if params:
            url += "?" + urllib.parse.urlencode(params)
        last = None
        for intento in range(self.retries):
            try:
                req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
                with urllib.request.urlopen(req, timeout=self.timeout) as r:
                    return json.loads(r.read().decode())
            except Exception as e:  # red, 4xx/5xx, JSON
                last = e
                time.sleep(1 + intento)
        raise BinanceError(f"{path} {params}: {last}")

    # --- datos generales -------------------------------------------------
    def exchange_info(self):
        return self._get("/fapi/v1/exchangeInfo")

    def server_time_ms(self):
        return int(self._get("/fapi/v1/time")["serverTime"])

    # --- precios ---------------------------------------------------------
    def premium_index(self, symbol):
        """Devuelve (mark_price, index_price)."""
        d = self._get("/fapi/v1/premiumIndex", {"symbol": symbol})
        return float(d["markPrice"]), float(d["indexPrice"])

    def agg_trades(self, symbol, start_ms=None, end_ms=None, from_id=None, limit=1000):
        """Trades agregados como lista de dicts {t (ms), p (precio), q (cantidad)}.

        Binance solo permite ventanas de tiempo de menos de 1 hora y de los
        últimos 2 días: suficiente para operar en vivo.
        """
        p = {"symbol": symbol, "limit": limit}
        if from_id is not None:
            p["fromId"] = int(from_id)
        if start_ms is not None:
            p["startTime"] = int(start_ms)
        if end_ms is not None:
            p["endTime"] = int(end_ms)
        datos = self._get("/fapi/v1/aggTrades", p)
        if not isinstance(datos, list):
            raise BinanceError(f"aggTrades {symbol}: {datos}")
        return [{"t": int(x["T"]), "p": float(x["p"]), "q": float(x["q"])} for x in datos]

    def first_trade(self, symbol):
        """Primer trade del contrato, o None si todavía no hubo ninguno."""
        try:
            r = self.agg_trades(symbol, from_id=0, limit=1)
        except BinanceError:
            return None
        return r[0] if r else None
