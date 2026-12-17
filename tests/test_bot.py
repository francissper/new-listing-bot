import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from nlbot import estrategia as E  # noqa: E402
from nlbot.bot import Bot  # noqa: E402
from nlbot.papel import OperacionPapel  # noqa: E402
from nlbot.registro import Registro  # noqa: E402

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
with open(os.path.join(RAIZ, "config.example.json"), encoding="utf-8") as f:
    CFG = json.load(f)
CFG["avisos"]["mac"] = False

MIN = 60_000


def ms(texto_utc):
    return int(datetime.strptime(texto_utc, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc).timestamp() * 1000)


class Reloj:
    def __init__(self, t):
        self.t = t

    def __call__(self):
        return self.t


class AvisosFalsos:
    def __init__(self):
        self.enviados = []

    def enviar(self, titulo, mensaje, urgente=False):
        self.enviados.append((titulo, mensaje))


class DespertadorFalso:
    def mantener_hasta(self, hasta, ahora):
        self.hasta = hasta


class APIFalsa:
    """Mercado simulado: contratos, trades por símbolo e Index fijo."""

    def __init__(self, reloj, contratos, trades, index):
        self.reloj = reloj
        self.contratos = contratos
        self.trades = trades  # symbol -> lista ordenada de {t, p, q}
        self.index = index

    def exchange_info(self):
        return {"symbols": [
            {"symbol": s, "contractType": "TRADIFI_PERPETUAL", "underlyingType": tipo, "onboardDate": ob,
             "status": "TRADING" if self.reloj() >= ob else "PENDING_TRADING"}
            for s, ob, tipo in self.contratos
        ]}

    def first_trade(self, s):
        tr = [t for t in self.trades.get(s, []) if t["t"] <= self.reloj()]
        return tr[0] if tr else None

    def agg_trades(self, s, start_ms=None, end_ms=None, from_id=None, limit=1000):
        assert end_ms - start_ms < 60 * MIN, "ventana de más de 1 hora"
        tr = [t for t in self.trades.get(s, []) if start_ms <= t["t"] <= end_ms and t["t"] <= self.reloj()]
        return tr[:limit]

    def premium_index(self, s):
        return self.index[s], self.index[s]


def serie(inicio, precios_por_seg):
    """Trades cada segundo desde `inicio` con los precios dados."""
    return [{"t": inicio + i * 1000, "p": p, "q": 1.0} for i, p in enumerate(precios_por_seg)]


class TestReglas(unittest.TestCase):
    def test_tipos(self):
        self.assertTrue(E.tipo_valido("EQUITY"))
        self.assertTrue(E.tipo_valido("HK_EQUITY"))
        self.assertTrue(E.tipo_valido("COMMODITY"))
        self.assertFalse(E.tipo_valido("FX"))
        self.assertFalse(E.tipo_valido("PREMARKET"))
        self.assertFalse(E.tipo_valido("COIN"))

    def test_bolsa_eeuu(self):
        # 04:30 hora Perú en invierno = 04:30 NY: cerrada
        self.assertFalse(E.bolsa_eeuu_abierta(ms("2026-12-16 09:30:00")))
        # 10:00 NY en invierno = 15:00 UTC: abierta
        self.assertTrue(E.bolsa_eeuu_abierta(ms("2026-12-16 15:00:00")))
        # GPRO: 3 sep 2026 13:45 UTC = 09:45 NY (verano): abierta
        self.assertTrue(E.bolsa_eeuu_abierta(ms("2026-09-03 13:45:00")))
        # sábado
        self.assertFalse(E.bolsa_eeuu_abierta(ms("2026-12-19 15:00:00")))

    def test_decidir(self):
        t = ms("2026-12-16 09:31:00")
        self.assertTrue(E.decidir(1.0, t, CFG)[0])
        self.assertFalse(E.decidir(0.7, t, CFG)[0])
        self.assertFalse(E.decidir(27.0, t, CFG)[0])  # prima anormal
        self.assertFalse(E.decidir(1.0, ms("2026-12-16 15:00:00"), CFG)[0])  # bolsa abierta

    def test_lotes(self):
        cs = [{"symbol": "A", "onboard_ms": 0}, {"symbol": "B", "onboard_ms": 5 * MIN},
              {"symbol": "C", "onboard_ms": 10 * 60 * MIN}]
        lotes = E.agrupar_lotes(cs, 180)
        self.assertEqual([[c["symbol"] for c in l] for l in lotes], [["A", "B"], ["C"]])

    def test_tamano(self):
        cfg = dict(CFG, etapa=3)
        margen, pos = E.tamano(2000, cfg)
        self.assertAlmostEqual(margen, 1300)
        self.assertAlmostEqual(pos, 6500)

    def test_papel_stop(self):
        op = OperacionPapel("X", "L", 0, 100.0, 99.0, 1.0, CFG, 2000, 400, 2000)
        self.assertTrue(op.actualizar([{"t": 1000, "p": 101.0, "q": 1}, {"t": 2000, "p": 103.5, "q": 1}], 2000))
        self.assertEqual(op.motivo_salida, "stop")
        self.assertAlmostEqual(op.resultado_pct, -3.1)
        self.assertAlmostEqual(op.resultado_usd, -62.0)

    def test_papel_tiempo(self):
        op = OperacionPapel("X", "L", 0, 100.0, 99.0, 1.0, CFG, 2000, 400, 2000)
        self.assertFalse(op.actualizar([{"t": 30 * MIN, "p": 99.5, "q": 1}], 30 * MIN))
        self.assertTrue(op.actualizar([{"t": 59 * MIN, "p": 99.0, "q": 1}, {"t": 61 * MIN, "p": 150, "q": 1}], 61 * MIN))
        self.assertEqual(op.motivo_salida, "60 minutos")
        self.assertAlmostEqual(op.resultado_pct, 0.9)


class TestLoteCompleto(unittest.TestCase):
    def preparar(self, t0, precios_b):
        reloj = Reloj(t0 - 30 * MIN)
        a0, b0 = t0, t0 + 5 * MIN
        trades = {
            # AAA: abre con +0,6 % y al minuto 1 está en +0,3 % -> sin señal
            "AAAUSDT": serie(a0 + 2000, [100.6] * 30 + [100.3] * 4000),
            # BBB: según el caso
            "BBBUSDT": serie(b0 + 1000, precios_b),
        }
        api = APIFalsa(reloj, [("AAAUSDT", a0, "EQUITY"), ("BBBUSDT", b0, "EQUITY"), ("EURUSDUSDC", a0, "FX")],
                       trades, {"AAAUSDT": 100.0, "BBBUSDT": 100.0, "EURUSDUSDC": 1.0})
        tmp = tempfile.mkdtemp()
        reg = Registro(os.path.join(tmp, "registro"))
        av = AvisosFalsos()
        bot = Bot(CFG, api, av, reg, os.path.join(tmp, "estado.json"), reloj=reloj, despertador=DespertadorFalso())
        return bot, reloj, av, reg

    def correr_hasta(self, bot, reloj, fin, paso=1000):
        while reloj.t < fin:
            bot.tick()
            reloj.t += paso

    def test_senal_y_cierre_por_tiempo(self):
        t0 = ms("2026-12-21 09:30:00")  # lunes 04:30 hora Perú
        # BBB: abre en 102, al minuto 1 sigue en 101.2 (+1,2 %), luego baja a 100.2
        precios = [102.0] * 55 + [101.2] * 300 + [100.2] * 4000
        bot, reloj, av, reg = self.preparar(t0, precios)
        self.correr_hasta(bot, reloj, t0 + 5 * MIN + 75 * MIN)
        titulos = [t for t, _ in av.enviados]
        self.assertTrue(any(t.startswith("⏰ Lote") for t in titulos))
        self.assertTrue(any("Sin señal en AAA" in t for t in titulos))
        self.assertTrue(any(t.startswith("🚨 Señal BBB") for t in titulos))
        self.assertTrue(any(t.startswith("Cerrada BBB (60 minutos)") for t in titulos))
        with open(reg.ops_path, encoding="utf-8") as f:
            filas = f.read().strip().splitlines()
        self.assertEqual(len(filas), 2)
        resultado = float(filas[1].split(",")[11])
        self.assertAlmostEqual(resultado, (1 - 100.2 / 101.2) * 100 - 0.1, places=2)
        # el contrato de divisas se ignora
        self.assertNotIn("EURUSDUSDC", bot.estado["contratos"])
        # cuenta en papel: etapa 1 = 20 % de margen a 5x = posición de $2.000
        self.assertAlmostEqual(bot.estado["cuenta_usd"], 2000 + 2000 * resultado / 100, places=0)

    def test_stop(self):
        t0 = ms("2026-12-21 09:30:00")
        precios = [102.0] * 55 + [101.2] * 300 + [104.5] * 4000
        bot, reloj, av, reg = self.preparar(t0, precios)
        self.correr_hasta(bot, reloj, t0 + 5 * MIN + 20 * MIN)
        self.assertTrue(any(t.startswith("Cerrada BBB (stop)") for t, _ in av.enviados))

    def test_bolsa_abierta_no_opera(self):
        t0 = ms("2026-12-21 15:00:00")  # 10:00 Nueva York
        precios = [102.0] * 55 + [101.2] * 4000
        bot, reloj, av, reg = self.preparar(t0, precios)
        self.correr_hasta(bot, reloj, t0 + 15 * MIN)
        self.assertFalse(any(t.startswith("🚨") for t, _ in av.enviados))
        self.assertEqual(bot.estado["evaluados"]["BBBUSDT"]["motivo"], "bolsa de EE.UU. abierta")

    def test_sin_trades_ultimos_5s_usa_ultimo_precio(self):
        # caso FTNT 17-dic: primer trade con prima alta, luego calma y ningún trade
        # en los 5 s previos al minuto 1 -> se usa el último precio, no el primero
        t0 = ms("2026-12-21 09:30:00")
        bot, reloj, av, reg = self.preparar(t0, [])
        b1 = t0 + 5 * MIN + 1000
        bot.api.trades["BBBUSDT"] = [{"t": b1, "p": 101.5, "q": 1.0}] + serie(b1 + 1000, [100.1] * 40)
        self.correr_hasta(bot, reloj, t0 + 5 * MIN + 3 * MIN)
        ev = bot.estado["evaluados"]["BBBUSDT"]
        self.assertFalse(any(t.startswith("🚨") for t, _ in av.enviados))
        self.assertAlmostEqual(ev["prima"], 0.1, places=2)

    def test_bot_tarde_no_opera(self):
        t0 = ms("2026-12-21 09:30:00")
        precios = [102.0] * 55 + [101.2] * 4000
        bot, reloj, av, reg = self.preparar(t0, precios)
        bot.tick()  # ve los contratos
        reloj.t = t0 + 5 * MIN + 3 * MIN  # la Mac despertó tarde
        bot.tick()
        self.assertEqual(bot.estado["evaluados"]["BBBUSDT"]["decision"], "no evaluado")

    def test_mac_despierta_45_min_antes(self):
        t0 = ms("2026-12-21 09:30:00")  # lote 04:30 hora Perú; la Mac despierta 03:50
        bot, reloj, av, reg = self.preparar(t0, [102.0] * 4000)
        reloj.t = t0 - 40 * MIN
        bot.tick()
        self.assertTrue(hasattr(bot.despertador, "hasta"))
        self.assertTrue(bot.hay_actividad(reloj.t))
        self.assertGreater(bot.despertador.hasta, t0 + 60 * MIN)

    def test_estado_sobrevive_reinicio(self):
        t0 = ms("2026-12-21 09:30:00")
        precios = [102.0] * 55 + [101.2] * 300 + [100.2] * 4000
        bot, reloj, av, reg = self.preparar(t0, precios)
        self.correr_hasta(bot, reloj, t0 + 5 * MIN + 10 * MIN)
        self.assertEqual(len(bot.estado["abiertas"]), 1)
        bot2 = Bot(CFG, bot.api, av, reg, bot.estado_path, reloj=reloj, despertador=DespertadorFalso())
        self.correr_hasta(bot2, reloj, t0 + 5 * MIN + 75 * MIN)
        self.assertEqual(len(bot2.estado["abiertas"]), 0)
        self.assertTrue(any(t.startswith("Cerrada BBB") for t, _ in av.enviados))


if __name__ == "__main__":
    unittest.main()
