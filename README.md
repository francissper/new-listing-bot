# new-listing-bot

Bot de la **estrategia de prima de lanzamiento (versión B)** para los nuevos perps TradFi de Binance Futures.

**Fase 1: observador en papel.** Usa solo datos públicos de Binance: no necesita claves API, no opera y no toca tu cuenta.

## Qué hace

1. Cada 5 minutos revisa en Binance si hay perps TradFi nuevos programados (acciones y ETF de EE.UU. y Asia, materias primas). Ignora cripto, Pre-Market, Pre-IPO y divisas.
2. **15 minutos antes** del lote te avisa con la lista y la hora de cada símbolo, y mantiene la Mac despierta hasta que termine.
3. **Al minuto 1** de cada símbolo, en orden, mide la prima: (precio ÷ Index − 1) × 100.
   - Si es **≥ 0,8 %**, la **bolsa de EE.UU. está cerrada** y no es anormal (> 5 %) → **señal**: te avisa con la entrada, el stop, la hora de salida y el tamaño, y abre una operación **en papel**.
   - Si no, te dice por qué no hay señal y pasa al siguiente.
   - Una sola operación por lote.
4. Sigue la operación con los trades reales: cierra en el **stop de 3 %** o **a los 60 minutos**, y te avisa el resultado.
5. Guarda todo en `registro/observaciones.csv` (cada símbolo evaluado) y `registro/operaciones.csv` (cada operación en papel, con su resultado en % y en US$).

Con cada aviso de señal puedes además **operar a mano** en Binance si quieres.

## Horarios (hora Perú)

| Qué | Cuándo |
|---|---|
| Lotes de acciones de EE.UU. | Lunes a viernes, casi siempre **04:30** (un símbolo cada ~5 min) |
| Lotes de Asia | A veces de noche (ej. 21:35) |
| Aviso previo del bot | 15 min antes del primer símbolo |
| Señal | Minuto 1 de cada símbolo (ej. 04:31) |
| Cierre | 60 min después de la entrada (ej. 05:31) |

**La Mac no necesita estar encendida todo el día.** Se despierta sola de lunes a viernes a las **03:50**, el bot revisa si hay lote ese día y:
- si hay lote, la mantiene despierta desde 45 minutos antes hasta que cierra la última operación (~05:55);
- si no hay lote, la deja volver a dormirse.

Requisitos: enchufada, con la tapa abierta y con tu sesión iniciada (el bot corre dentro de tu sesión). Los lotes de Asia que abren de noche solo se registran si la Mac está despierta a esa hora.

## Instalación (una vez)

1. Descarga el repositorio (botón **Code → Download ZIP** en GitHub, o `git clone`) y déjalo en una carpeta fija, por ejemplo `~/new-listing-bot`. No uses Documentos, Escritorio, Descargas ni iCloud Drive: macOS no deja que el bot las lea cuando arranca solo.
2. Abre **Terminal** en esa carpeta y corre:
   ```bash
   bash scripts/instalar_mac.sh
   ```
   Crea `config.json`, prueba las reglas, instala el bot como servicio (arranca solo al iniciar sesión y se reinicia si se cae) y te muestra los contratos programados.
3. Energía (te pedirá tu contraseña de la Mac):
   ```bash
   sudo pmset repeat wakeorpoweron MTWRF 03:50:00   # despertar de lunes a viernes a las 03:50
   pmset -g sched                                    # comprobar que quedó programado
   ```
   macOS admite un solo horario de despertar repetido: este reemplaza cualquier otro que tuvieras.
   Con la tapa cerrada y sin monitor externo, una MacBook no despierta del todo: déjala abierta.
4. Prueba los avisos:
   ```bash
   python3 -m nlbot --probar-aviso
   ```

### Avisos en el celular (opcional, recomendado)

Las notificaciones de macOS solo se ven en la Mac. Para recibirlas en el celular:
1. Instala la app gratuita **ntfy** en tu celular.
2. Inventa un nombre de tema difícil de adivinar, por ejemplo `nlbot-francis-7h3k9`, y suscríbete a él en la app.
3. Ponlo en `config.json`: `"avisos": {"mac": true, "ntfy_tema": "nlbot-francis-7h3k9"}`.
4. Reinicia el bot: `bash scripts/instalar_mac.sh`.

## Comandos útiles

```bash
python3 -m nlbot --proximos        # contratos TradFi programados y si la bolsa de EE.UU. estará abierta
tail -f logs/bot.log               # ver lo que hace en vivo
bash scripts/desinstalar_mac.sh    # detenerlo
python3 -m unittest discover -s tests   # pruebas
```

## Configuración (`config.json`)

| Campo | Para qué | Valor inicial |
|---|---|---|
| `cuenta_inicial_usd` | Cuenta en papel (se reinvierte) | 2000 |
| `prima_minima_pct` | Prima mínima al minuto 1 | 0.8 |
| `filtro_bolsa_eeuu` | No operar con la bolsa de EE.UU. abierta | true |
| `stop_pct` / `minutos_salida` | Stop y salida por tiempo | 3 / 60 |
| `apalancamiento` / `etapa` | Plan escalonado: etapa 1 = 20 % de margen, 2 = 40 %, 3 = 65 % | 5 / 1 |
| `simbolos_excluidos` | Símbolos a saltar (ej. acciones con resultados ese día): `["RBLXUSDT"]` | [] |
| `subir_registro_git` | Subir el registro a GitHub tras cada operación (para que Claude lo revise) | false |

## Límites de esta versión

- **No revisa fechas de resultados trimestrales**: la revisión de las 22:34 te las indica; si una acción reporta ese día o el siguiente, agrégala a `simbolos_excluidos`.
- No considera feriados de EE.UU. para el filtro de bolsa (en un feriado no opera; es conservador).
- La "prima del primer trade" del registro usa el Index del minuto 1 (aproximado); la decisión usa el Index real del momento.
- Si la Mac despierta tarde (más de 20 s después del minuto 1), no opera ese símbolo: lo anota como "no evaluado".

## Fases

| Fase | Qué cambia | Cuándo |
|---|---|---|
| **1. Papel (esta)** | Mide, avisa y registra; no opera | Ahora |
| 2. Ejecutor pequeño | Abre la orden real con tu clave API (solo futuros, sin retiros, limitada a tu IP), etapa 1 | Tras 5 señales en papel parecidas al backtest |
| 3. Escalado | Etapas 2 y 3 del plan, con el freno (−15 % desde el máximo o 2 pérdidas seguidas → bajar una etapa) | Tras 5 operaciones reales buenas |

Nada de esto es asesoría financiera.
