"""Núcleo compartido por la web (servidor.py) y la app de escritorio (escritorio.py).

Descarga velas públicas de Binance, calcula los indicadores de smartmoneyconcepts y dibuja el gráfico
con las MISMAS funciones de tests/generate_gif.py. Cada traza/forma/anotación queda etiquetada con su
indicador (campo `name` = "smc:<grupo>") para que la interfaz pueda mostrarlos u ocultarlos sin recalcular.
"""
import os
import sys
import time
from pathlib import Path

os.environ.setdefault("SMC_CREDIT", "0")
AQUI = Path(__file__).resolve().parent
sys.path.insert(0, str(AQUI))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import plotly.graph_objects as go  # noqa: E402
from smartmoneyconcepts.smc import smc  # noqa: E402

# Funciones de dibujo originales (todo lo anterior a la descarga de datos del script del GIF).
# Se quitan los imports que solo servían para crear el GIF, así también corre en el navegador (Pyodide).
_codigo = (AQUI / "tests" / "generate_gif.py").read_text(encoding="utf-8").split("df = import_data(")[0]
_codigo = "\n".join(l for l in _codigo.splitlines()
                    if not l.startswith(("from binance", "import imageio", "from PIL", "from io")))
DIBUJO: dict = {}
exec(compile(_codigo, "generate_gif.py", "exec"), DIBUJO)

TEMPORALIDADES = ["1m", "5m", "15m", "30m", "1h", "4h", "1d"]
GRUPOS = {
    "fvg": "Fair Value Gaps",
    "swings": "Swing highs / lows",
    "bos": "BOS / CHOCH",
    "ob": "Order Blocks",
    "liq": "Liquidez",
    "phl": "Máx./mín. previos",
    "ses": "Sesión de Londres",
    "ret": "Retrocesos",
}

_cache: dict = {}


# data-api.binance.vision es el espejo oficial de datos públicos (no está bloqueado por país)
BINANCE = ["https://data-api.binance.vision/api/v3/klines", "https://api.binance.com/api/v3/klines"]


def df_desde_klines(klines) -> pd.DataFrame:
    df = pd.DataFrame(klines).iloc[:, :6].astype(float)
    df.columns = ["timestamp", "open", "high", "low", "close", "volume"]
    df = df.set_index("timestamp")
    df.index = pd.to_datetime(df.index, unit="ms").strftime("%Y-%m-%d %H:%M:%S")
    return df


def velas(simbolo: str, temporalidad: str, cantidad: int) -> pd.DataFrame:
    """Últimas `cantidad` velas spot de Binance (API pública, sin clave). Caché de 20 s."""
    import requests

    clave = (simbolo, temporalidad, cantidad)
    if clave in _cache and time.time() - _cache[clave][0] < 20:
        return _cache[clave][1]
    params = {"symbol": simbolo, "interval": temporalidad, "limit": min(cantidad, 1000)}
    error = None
    for url in BINANCE:
        try:
            r = requests.get(url, params=params, timeout=15)
        except requests.RequestException as e:
            error = e
            continue
        if r.status_code == 400:
            raise ValueError(f"Binance no reconoce el símbolo «{simbolo}».")
        if r.ok:
            df = df_desde_klines(r.json())
            _cache[clave] = (time.time(), df)
            return df
        error = f"HTTP {r.status_code}"
    raise RuntimeError(error)


def _etiquetar(fig, grupo, desde):
    """Marca con el grupo todo lo que se añadió a la figura desde `desde`."""
    n_trazas, n_formas, n_notas = desde
    for t in fig.data[n_trazas:]:
        t.name = f"smc:{grupo}"
    for s in (fig.layout.shapes or ())[n_formas:]:
        s.name = f"smc:{grupo}"
    for a in (fig.layout.annotations or ())[n_notas:]:
        a.name = f"smc:{grupo}"


def _conteo(fig):
    return len(fig.data), len(fig.layout.shapes or ()), len(fig.layout.annotations or ())


def _num(x):
    return None if x is None or (isinstance(x, float) and np.isnan(x)) else float(x)


def resumen(df, swings, bos, ob, fvg, liq):
    """Lectura rápida del mercado para el panel lateral."""
    precio = float(df["close"].iloc[-1])
    out = {"precio": precio, "cambio": float(df["close"].iloc[-1] / df["open"].iloc[0] - 1) * 100}

    # Última ruptura de estructura -> sesgo
    ultimo = None
    for i in range(len(bos) - 1, -1, -1):
        b, c = bos["BOS"].iloc[i], bos["CHOCH"].iloc[i]
        if not np.isnan(b) or not np.isnan(c):
            tipo = "CHOCH" if not np.isnan(c) else "BOS"
            dirn = c if not np.isnan(c) else b
            ultimo = {"tipo": tipo, "alcista": bool(dirn > 0), "nivel": _num(bos["Level"].iloc[i]),
                      "fecha": df.index[i]}
            break
    out["estructura"] = ultimo

    # Order blocks aún no mitigados, ordenados por cercanía al precio
    obs = []
    for i in range(len(ob)):
        if not np.isnan(ob["OB"].iloc[i]) and ob["MitigatedIndex"].iloc[i] == 0:
            top, bot = float(ob["Top"].iloc[i]), float(ob["Bottom"].iloc[i])
            obs.append({"alcista": bool(ob["OB"].iloc[i] > 0), "top": top, "bottom": bot,
                        "fuerza": _num(ob["Percentage"].iloc[i]), "fecha": df.index[i],
                        "distancia": (min(abs(precio - top), abs(precio - bot)) / precio) * 100})
    out["order_blocks"] = sorted(obs, key=lambda o: o["distancia"])[:4]

    fvgs = []
    for i in range(len(fvg)):
        if not np.isnan(fvg["FVG"].iloc[i]) and fvg["MitigatedIndex"].iloc[i] == 0:
            top, bot = float(fvg["Top"].iloc[i]), float(fvg["Bottom"].iloc[i])
            fvgs.append({"alcista": bool(fvg["FVG"].iloc[i] > 0), "top": top, "bottom": bot,
                         "distancia": (min(abs(precio - top), abs(precio - bot)) / precio) * 100})
    out["fvg_abiertos"] = sorted(fvgs, key=lambda f: f["distancia"])[:4]
    out["fvg_total"] = len(fvgs)

    pools = []
    for i in range(len(liq)):
        if not np.isnan(liq["Liquidity"].iloc[i]) and liq["Swept"].iloc[i] == 0:
            pools.append({"arriba": bool(liq["Liquidity"].iloc[i] > 0), "nivel": float(liq["Level"].iloc[i])})
    out["liquidez"] = pools[-4:]
    return out


def grafico(simbolo="BTCUSDT", temporalidad="15m", cantidad=100, swing_length=5):
    """Devuelve (figura plotly, resumen) listos para enviar a la interfaz."""
    simbolo = simbolo.upper().strip()
    if temporalidad not in TEMPORALIDADES:
        raise ValueError(f"Temporalidad no válida: {temporalidad}")
    cantidad = max(30, min(int(cantidad), 1000))
    return construir(velas(simbolo, temporalidad, cantidad), simbolo, temporalidad, swing_length)


def respuesta_json(fig, info) -> str:
    """Lo que recibe la interfaz: figura + resumen + nombres de las capas."""
    import json
    return '{"fig":%s,"info":%s,"grupos":%s}' % (
        fig.to_json(), json.dumps(info), json.dumps(GRUPOS, ensure_ascii=False))


def json_desde_klines(texto: str, simbolo: str, temporalidad: str) -> str:
    """Usado por la versión web: el navegador descarga las velas y Python (Pyodide) hace el resto."""
    import json
    return respuesta_json(*construir(df_desde_klines(json.loads(texto)), simbolo.upper(), temporalidad))


def construir(df, simbolo, temporalidad, swing_length=5):
    fig = go.Figure(data=[go.Candlestick(
        x=df.index, open=df["open"], high=df["high"], low=df["low"], close=df["close"],
        increasing_line_color="#77dd76", decreasing_line_color="#ff6962", name="velas")])

    swings = smc.swing_highs_lows(df, swing_length=swing_length)
    datos = {
        "fvg": smc.fvg(df, join_consecutive=True),
        "bos": smc.bos_choch(df, swings),
        "ob": smc.ob(df, swings),
        "liq": smc.liquidity(df, swings),
        "phl": smc.previous_high_low(df, time_frame="4h"),
        "ses": smc.sessions(df, session="London"),
        "ret": smc.retracements(df, swings),
    }
    pasos = [
        ("fvg", "add_FVG", datos["fvg"]), ("swings", "add_swing_highs_lows", swings),
        ("bos", "add_bos_choch", datos["bos"]), ("ob", "add_OB", datos["ob"]),
        ("liq", "add_liquidity", datos["liq"]), ("phl", "add_previous_high_low", datos["phl"]),
        ("ses", "add_sessions", datos["ses"]), ("ret", "add_retracements", datos["ret"]),
    ]
    for grupo, funcion, valores in pasos:
        antes = _conteo(fig)
        fig = DIBUJO[funcion](fig, df, valores)
        _etiquetar(fig, grupo, antes)

    fig.update_layout(
        xaxis_rangeslider_visible=False, showlegend=False, dragmode="pan",
        margin=dict(l=10, r=60, t=10, b=30), hovermode="x unified",
        plot_bgcolor="rgba(0,0,0,0)", paper_bgcolor="rgba(0,0,0,0)", font=dict(color="#c9d1dc"),
        xaxis=dict(gridcolor="rgba(140,160,190,0.08)"),
        yaxis=dict(gridcolor="rgba(140,160,190,0.08)", side="right"),
    )
    info = resumen(df, swings, datos["bos"], datos["ob"], datos["fvg"], datos["liq"])
    info.update(simbolo=simbolo, temporalidad=temporalidad, velas=len(df), actualizado=df.index[-1])
    return fig, info


if __name__ == "__main__":
    f, r = grafico()
    print(len(f.data), "trazas", len(f.layout.shapes), "formas")
    print(r)
