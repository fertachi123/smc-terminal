// Versión web sin servidor: Python (Pyodide) corre en el navegador con la librería smartmoneyconcepts
// y las mismas funciones de dibujo; las velas se piden directo a la API pública de Binance.
window.SMC_PY = (() => {
  const ARCHIVOS = ["smartmoneyconcepts/__init__.py", "smartmoneyconcepts/smc.py", "tests/generate_gif.py", "smc_core.py"];
  const BINANCE = ["https://data-api.binance.vision/api/v3/klines", "https://api.binance.com/api/v3/klines"];
  let listo = null;

  async function preparar(progreso) {
    progreso("Cargando Python en el navegador (solo la primera vez)…");
    const py = await loadPyodide();
    progreso("Cargando pandas y numpy…");
    await py.loadPackage(["numpy", "pandas", "micropip"]);
    progreso("Instalando plotly…");
    await py.runPythonAsync('import micropip\nawait micropip.install("plotly==7.2.0")');
    progreso("Cargando indicadores SMC…");
    for (const f of ARCHIVOS) {
      const r = await fetch("py/" + f);
      if (!r.ok) throw new Error("Falta el archivo py/" + f);
      const carpeta = f.includes("/") ? "/app/" + f.slice(0, f.lastIndexOf("/")) : "/app";
      py.FS.mkdirTree(carpeta);
      py.FS.writeFile("/app/" + f, await r.text());
    }
    py.runPython('import sys, os\nos.environ["SMC_CREDIT"]="0"\nsys.path.insert(0, "/app")\nimport smc_core');
    return py;
  }

  async function klines(simbolo, tf, velas) {
    let ultimo = "sin respuesta";
    for (const base of BINANCE) {
      try {
        const r = await fetch(`${base}?symbol=${encodeURIComponent(simbolo)}&interval=${tf}&limit=${Math.min(Math.max(velas, 30), 1000)}`);
        if (r.status === 400) throw Object.assign(new Error(`Binance no reconoce el símbolo «${simbolo}».`), { final: true });
        if (r.ok) return await r.text();
        ultimo = "HTTP " + r.status;
      } catch (e) { if (e.final) throw e; ultimo = e.message; }
    }
    throw new Error("No se pudieron obtener velas de Binance: " + ultimo);
  }

  return async (simbolo, tf, velas, swing, progreso) => {
    if (!listo) listo = preparar(progreso).catch(e => { listo = null; throw e; });
    const [py, texto] = await Promise.all([listo, klines(simbolo, tf, velas)]);
    const f = py.globals.get("smc_core").json_desde_klines;
    try { return JSON.parse(f(texto, simbolo, tf, swing)); } finally { f.destroy(); }
  };
})();
