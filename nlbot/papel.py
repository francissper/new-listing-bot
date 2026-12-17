"""Operación en papel: corto con stop y salida por tiempo, con comisiones."""


class OperacionPapel:
    def __init__(self, symbol, lote, entrada_ms, entrada_precio, index, prima, cfg, cuenta_usd, margen, posicion):
        self.symbol = symbol
        self.lote = lote
        self.entrada_ms = entrada_ms
        self.entrada_precio = entrada_precio
        self.index = index
        self.prima = prima
        self.stop_precio = entrada_precio * (1 + cfg["stop_pct"] / 100)
        self.salida_objetivo_ms = entrada_ms + cfg["minutos_salida"] * 60_000
        self.comision_lado_pct = cfg["comision_lado_pct"]
        self.apalancamiento = cfg["apalancamiento"]
        self.cuenta_usd = cuenta_usd
        self.margen = margen
        self.posicion = posicion
        self.max_precio = entrada_precio
        self.ultimo_ms = entrada_ms
        self.ultimo_precio = entrada_precio
        self.cerrada = False
        self.salida_ms = None
        self.salida_precio = None
        self.motivo_salida = None

    def actualizar(self, trades, ahora_ms):
        """Procesa trades nuevos (ordenados). Cierra por stop o por tiempo. Devuelve True si cerró."""
        if self.cerrada:
            return True
        for t in trades:
            if t["t"] <= self.ultimo_ms:
                continue
            if t["t"] > self.salida_objetivo_ms:
                break
            self.ultimo_ms = t["t"]
            self.ultimo_precio = t["p"]
            self.max_precio = max(self.max_precio, t["p"])
            if t["p"] >= self.stop_precio:
                self._cerrar(t["t"], self.stop_precio, "stop")
                return True
        if ahora_ms >= self.salida_objetivo_ms:
            self._cerrar(self.salida_objetivo_ms, self.ultimo_precio, "60 minutos")
            return True
        return False

    def _cerrar(self, ms, precio, motivo):
        self.cerrada = True
        self.salida_ms = ms
        self.salida_precio = precio
        self.motivo_salida = motivo

    @property
    def resultado_pct(self):
        """Resultado del corto sobre la posición, neto de comisiones (entrada + salida)."""
        if self.salida_precio is None:
            return None
        return -(self.salida_precio / self.entrada_precio - 1) * 100 - 2 * self.comision_lado_pct

    @property
    def resultado_usd(self):
        r = self.resultado_pct
        return None if r is None else self.posicion * r / 100

    @property
    def peor_en_contra_pct(self):
        return (self.max_precio / self.entrada_precio - 1) * 100

    def a_dict(self):
        return dict(self.__dict__)

    @classmethod
    def desde_dict(cls, d):
        op = cls.__new__(cls)
        op.__dict__.update(d)
        return op
