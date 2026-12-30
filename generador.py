"""Historias de terror de Honduras y misterios del mundo -> video vertical -> TikTok.

  1. Gemini escribe la historia        4. ffmpeg arma el video con subtítulos
  2. Gemini TTS la narra               5. Buffer la publica en TikTok
     (respaldo gratis: Supertonic)
  3. Pixabay (o Pexels) pone los fondos (respaldo: escenas dibujadas)

Uso:  python generador.py                     (usa variables de entorno)
      python generador.py --historia x.json   (se salta la escritura con IA)
"""
import argparse, base64, io, json, math, os, random, re, subprocess, tarfile, time
import urllib.error, urllib.parse, urllib.request
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import soundfile as sf
from PIL import Image, ImageDraw, ImageFilter

# ------------------------------------------------------------------ AJUSTES
MODELOS_TEXTO = ["gemini-3.8-flash", "gemini-3.6-flash", "gemini-3.5-flash-lite"]
MODELOS_VOZ = ["gemini-3.8-flash-tts", "gemini-3.8-flash-lite-tts"]
VOZ_GEMINI = "Algenib"        # voz rasposa; otras: Charon, Kore, Puck
ESTILO_VOZ = ("narrador de leyendas de terror, español hondureño, voz grave y baja, "
              "ritmo pausado, tensión creciente, casi susurrando al final")
VOZ_RESPALDO = 6              # 6 grave y seria, 7 firme, 9 suave; 0 a 4 son de mujer
VOLUMEN_MUSICA = 0.5
HASHTAGS_FIJOS = "#terror #leyendas #misterio #honduras"
# --------------------------------------------------------------------------

RAIZ = Path(__file__).resolve().parent
SALIDA = RAIZ / "salida"
HISTORIAL = RAIZ / "historial.json"
ANCHO, ALTO, FPS, SR = 1080, 1920, 30, 44100
GEMINI = "https://generativelanguage.googleapis.com/v1beta/interactions"
SUPERTONIC = "sherpa-onnx-supertonic-3-tts-int8-2026-05-11"
URL_VOZ = "https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/" + SUPERTONIC + ".tar.bz2"


class ErrorHTTP(RuntimeError):
    def __init__(self, codigo, texto):
        super().__init__(f"HTTP {codigo}: {texto[:400]}")
        self.codigo = codigo


def http(url, datos=None, cabeceras=None, espera=180, metodo=None):
    c = {"User-Agent": "terror-hn/1.0", **(cabeceras or {})}
    if isinstance(datos, (dict, list)):
        datos = json.dumps(datos).encode()
        c.setdefault("Content-Type", "application/json")
    pet = urllib.request.Request(url, data=datos, headers=c, method=metodo)
    try:
        with urllib.request.urlopen(pet, timeout=espera) as r:
            return r.read()
    except urllib.error.HTTPError as e:
        raise ErrorHTTP(e.code, e.read().decode("utf-8", "replace")) from None


def ff(*args):
    r = subprocess.run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", *map(str, args)],
                       capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError("ffmpeg: " + r.stderr[-1500:])


# ---------------------------------------------------------------- 1. HISTORIA
def leer_historial():
    return json.loads(HISTORIAL.read_text("utf-8")) if HISTORIAL.exists() else []


def elegir_tema(historial):
    if os.getenv("TEMA", "").strip():
        t = os.environ["TEMA"].strip()
        return ("H" if "hondur" in t.lower() else "M"), t
    usados = {h.get("tema") for h in historial if h.get("estado") != "fallo"}
    for linea in (RAIZ / "temas.txt").read_text("utf-8").splitlines():
        if "|" in linea and not linea.lstrip().startswith("#"):
            tipo, tema = (x.strip() for x in linea.split("|", 1))
            if tema not in usados:
                return tipo.upper(), tema
    tipo = "M" if historial and historial[-1].get("tipo") == "H" else "H"
    return tipo, None


def gemini(modelo, contenido, espera=240, **extra):
    clave = os.environ["GEMINI_API_KEY"].strip()
    cuerpo = {"model": modelo, "input": [{"type": "user_input", "content": [contenido]}], **extra}
    r = json.loads(http(GEMINI, cuerpo, {"x-goog-api-key": clave}, espera))
    return [c for p in r.get("steps", []) if p.get("type") == "model_output"
            for c in p.get("content", [])]


def validar(h):
    esc = h["escenas"]
    if not 6 <= len(esc) <= 12:
        raise ValueError(f"trajo {len(esc)} escenas")
    for e in esc:
        e["texto"] = re.sub(r"[*_#<>\[\]{}\\]", "", str(e["texto"])).strip()
        e["busqueda"] = str(e["busqueda"]).strip()
        if not e["texto"] or not e["busqueda"]:
            raise ValueError("escena vacía")
    n = sum(len(e["texto"].split()) for e in esc)
    if not 110 <= n <= 260:
        raise ValueError(f"trajo {n} palabras")
    for k in ("titulo", "descripcion"):
        if not str(h[k]).strip():
            raise ValueError(f"falta {k}")
    h["hashtags"] = [str(x) for x in h.get("hashtags", [])][:4]
    return h


def escribir_historia(tipo, tema, historial):
    previos = "; ".join(h["titulo"] for h in historial[-200:] if h.get("titulo")) or "ninguno"
    if tipo == "H":
        marco = ("una leyenda o relato de terror de la tradición oral de Honduras. Ambienta con detalles "
                 "hondureños creíbles. Nárrala como leyenda (cuentan que, dicen los abuelos), no como noticia")
    else:
        marco = ("un misterio real del mundo. Usa solo hechos conocidos y documentados; si algo es teoría o "
                 "rumor, dilo. No inventes fechas, nombres, cifras ni citas. Si ya hay una explicación "
                 "aceptada, menciónala al final con intriga")
    pedido = f"""Eres guionista de videos cortos de terror para TikTok en español de Honduras.
Escribe {marco}.
Tema: {tema or "elige uno conocido que no esté en la lista de ya publicados"}.
Ya publicados (no repetir): {previos}.

Reglas:
- Entre 150 y 190 palabras en total, en 8 a 10 escenas de 1 o 2 frases cortas.
- La primera frase engancha en menos de 3 segundos. Nada de saludos.
- Tensión creciente y un cierre inquietante, con una pregunta corta para comentar.
- Miedo por atmósfera: sin sangre explícita, sin suicidio, sin daño gráfico a menores.
- No acuses de nada a personas reales vivas ni a familias o negocios reales.
- Números escritos con palabras. Sin emojis ni acotaciones en "texto".
- "busqueda": 2 a 4 palabras EN INGLÉS para hallar un video de archivo oscuro que muestre la escena
  (ej. "foggy forest night", "old church candle"). Sin nombres propios.

Responde SOLO con JSON:
{{"titulo":"máx. 6 palabras","escenas":[{{"texto":"...","busqueda":"..."}}],
"descripcion":"1 o 2 frases para TikTok","hashtags":["#...","#..."]}}"""
    error = None
    for intento in range(6):
        modelo = MODELOS_TEXTO[intento % len(MODELOS_TEXTO)]
        try:
            partes = gemini(modelo, {"type": "text", "text": pedido})
            txt = "".join(p.get("text", "") for p in partes if p.get("type") == "text")
            return validar(json.loads(txt[txt.index("{"):txt.rindex("}") + 1]))
        except ErrorHTTP as e:
            if e.codigo in (401, 403):
                raise SystemExit(f"Gemini rechazó la clave GEMINI_API_KEY. {e}")
            error = e
        except (ValueError, KeyError, TypeError, OSError) as e:
            error = e
        print(f"  {modelo}: {error}; reintento")
        time.sleep(5 * (intento + 1))
    raise SystemExit(f"No se pudo escribir la historia: {error}")


# --------------------------------------------------------------------- 2. VOZ
def frases(texto):
    return [f.strip() for f in re.split(r"(?<=[.!?…])\s+", texto) if f.strip()]


def peso(palabra):
    return len(palabra) + 2 + (9 if palabra[-1:] in ".!?…" else 5 if palabra[-1:] in ",;:" else 0)


def pausas(audio):
    """Centros de los silencios (s) y su duración, para cuadrar los subtítulos."""
    paso = SR // 100
    n = len(audio) // paso
    rms = np.sqrt((audio[:n * paso].reshape(n, paso) ** 2).mean(1) + 1e-12)
    callado = rms < max(rms.max() * 0.03, 1e-4)
    res, ini = [], None
    for i, c in enumerate(np.append(callado, False)):
        if c and ini is None:
            ini = i
        elif not c and ini is not None:
            if i - ini >= 12:
                res.append(((ini + i) / 200, (i - ini) / 100))
            ini = None
    return res


def voz_gemini(lista):
    texto = " ".join(f for _, f in lista)
    cont = {"type": "text", "text": texto,
            "annotations": [{"type": "speech_metadata", "style": ESTILO_VOZ}]}
    datos = None
    for modelo in MODELOS_VOZ:
        try:
            partes = gemini(modelo, cont, response_format={"type": "audio"},
                            generation_config={"speech_config": [{"voice": VOZ_GEMINI}]})
            datos = next(p["data"] for p in partes if p.get("type") == "audio")
            break
        except (ErrorHTTP, OSError, StopIteration, KeyError, ValueError) as e:
            print(f"  voz {modelo} no disponible: {e!r}"[:300])
    if not datos:
        return None
    audio, sr = sf.read(io.BytesIO(base64.b64decode(datos)), dtype="float32")
    if audio.ndim > 1:
        audio = audio.mean(1)
    if sr != SR:
        x = np.arange(int(len(audio) * SR / sr)) * sr / SR
        audio = np.interp(x, np.arange(len(audio)), audio).astype("float32")
    total = len(audio) / SR
    if total < 25:
        print("  la voz de Gemini salió cortada")
        return None
    # Reparte por peso y corrige cada corte con el silencio real más cercano
    pesos = [sum(map(peso, f.split())) for _, f in lista]
    sil, t, tiempos = pausas(audio), 0.0, []
    for i, p in enumerate(pesos):
        fin = t + (total - t) * p / sum(pesos[i:])
        if i < len(pesos) - 1:
            cerca = [(abs(c - fin) - d, c) for c, d in sil if abs(c - fin) < 1.6 and c > t + 0.4]
            if cerca:
                fin = min(cerca)[1]
        else:
            fin = total
        tiempos.append((t, fin))
        t = fin
    return audio, tiempos


def voz_respaldo(lista, climax):
    import sherpa_onnx as so
    d = Path(os.getenv("VOZ_DIR", RAIZ / "modelos"))
    d.mkdir(exist_ok=True)
    m = d / SUPERTONIC
    if not (m / "voice.bin").exists():
        with tarfile.open(fileobj=io.BytesIO(http(URL_VOZ, espera=600)), mode="r:bz2") as t:
            t.extractall(d, filter="data")
    p = lambda n: str(m / n)
    tts = so.OfflineTts(so.OfflineTtsConfig(model=so.OfflineTtsModelConfig(num_threads=os.cpu_count() or 2,
        supertonic=so.OfflineTtsSupertonicModelConfig(
            duration_predictor=p("duration_predictor.int8.onnx"), text_encoder=p("text_encoder.int8.onnx"),
            vector_estimator=p("vector_estimator.int8.onnx"), vocoder=p("vocoder.int8.onnx"),
            tts_json=p("tts.json"), unicode_indexer=p("unicode_indexer.bin"), voice_style=p("voice.bin")))))
    trozos, tiempos, t = [], [], 0.0
    for i, (esc, f) in enumerate(lista):
        g = so.GenerationConfig()
        g.sid, g.num_steps, g.extra = VOZ_RESPALDO, 20, {"lang": "es"}
        g.speed = 0.88 if esc == climax else 0.98
        r = tts.generate(f, g)
        a = np.asarray(r.samples, "float32")
        fuerte = np.flatnonzero(abs(a) > abs(a).max() * .012)      # quita silencios de las orillas
        a = a[max(fuerte[0] - 900, 0):fuerte[-1] + 2600]
        a = a / np.sqrt((a ** 2).mean()) * .1
        sig = lista[i + 1][0] if i + 1 < len(lista) else None
        hueco = 0.35 if sig == esc else 1.25 if sig == climax else 0.6
        a = np.concatenate([a, np.zeros(int(SR * hueco))]).astype("float32")
        trozos.append(a)
        tiempos.append((t, t + len(a) / SR))
        t += len(a) / SR
    return np.concatenate(trozos), tiempos


def eco(x, segundos, semilla, brillo=2600):
    """Reverberación de sala grande, en estéreo."""
    rng = np.random.default_rng(semilla)
    n = int(segundos * SR)
    k = rng.standard_normal((2, n)) * np.exp(-np.arange(n) / n * 6.5)
    F = np.fft.rfft(k)
    F *= 1 / (1 + (np.fft.rfftfreq(n, 1 / SR) / brillo) ** 2)
    k = np.fft.irfft(F, n)
    k /= np.sqrt((k ** 2).sum(1, keepdims=True))
    x = np.atleast_2d(x)
    L = x.shape[1] + n
    return np.fft.irfft(np.fft.rfft(x, L) * np.fft.rfft(k, L), L)[:, :x.shape[1]]


def tenebrosa(a, ini, fin):
    """Sala oscura + una segunda voz más grave que aparece solo en el clímax."""
    a = a / max(abs(a).max(), 1e-6)
    i0, i1 = int(ini * SR), int(fin * SR)
    tmp, tmp2 = SALIDA / "g1.wav", SALIDA / "g2.wav"
    sf.write(tmp, a[i0:i1], SR)
    ff("-i", tmp, "-af", f"asetrate={int(SR * .74)},aresample={SR},atempo={1 / .74:.5f},lowpass=f=2200", tmp2)
    g, _ = sf.read(tmp2, dtype="float32")
    g = g[:i1 - i0]
    capa = np.zeros(len(a), "float32")
    capa[i0:i0 + len(g)] = g * .5
    seca = a + capa
    y = np.stack([seca, seca]) + eco(a + capa * 1.6, 2.4, 5) * .16
    tmp.unlink(), tmp2.unlink()
    return y / abs(y).max() * .92


def narrar(historia):
    climax = len(historia["escenas"]) - 2
    lista = [(i, f) for i, e in enumerate(historia["escenas"]) for f in frases(e["texto"])]
    r = voz_gemini(lista) if os.getenv("GEMINI_API_KEY") else None
    if r is None:
        print("  uso la voz de respaldo")
        r = voz_respaldo(lista, climax)
    audio, tiempos = r
    audio = np.concatenate([audio, np.zeros(int(SR * 2.6), "float32")])  # cola final
    total = len(audio) / SR
    inicio = {}
    for (esc, _), (a, _) in zip(lista, tiempos):
        inicio.setdefault(esc, a)
    cortes = [inicio[i] for i in range(len(historia["escenas"]))] + [total]
    cortes[0] = 0.0
    sf.write(SALIDA / "voz.wav", tenebrosa(audio, cortes[climax], cortes[climax + 1]).T, SR)
    np.save(SALIDA / "seca.npy", audio)
    return [f for _, f in lista], tiempos, cortes, total


# ------------------------------------------------------------------ 3. FONDOS
def buscar_pexels(consulta, usados):
    clave = os.getenv("PEXELS_API_KEY", "").strip()
    if not clave:
        return None
    for q in (consulta, "dark foggy night"):
        try:
            u = "https://api.pexels.com/v1/videos/search?" + urllib.parse.urlencode(
                {"query": q, "orientation": "portrait", "size": "medium", "per_page": 15})
            videos = json.loads(http(u, cabeceras={"Authorization": clave})).get("videos", [])
        except (ErrorHTTP, OSError, ValueError) as e:
            print(f"  Pexels: {e}")
            return None
        for v in videos:
            arch = [f for f in v["video_files"] if f.get("file_type") == "video/mp4"
                    and (f.get("height") or 0) >= 1280 and (f.get("height") or 0) > (f.get("width") or 0)]
            if v["id"] in usados or not arch:
                continue
            usados.add(v["id"])
            f = min(arch, key=lambda f: abs(f["height"] - ALTO))
            return f["link"], v.get("user", {}).get("name", "")
    return None


def buscar_pixabay(consulta, usados, cache={}):
    clave = os.getenv("PIXABAY_API_KEY", "").strip()
    if not clave:
        return None
    for q in dict.fromkeys((consulta, " ".join(consulta.split()[:2]), "foggy forest night", "dark clouds moon")):
        if q not in cache:
            try:
                u = "https://pixabay.com/api/videos/?" + urllib.parse.urlencode(
                    {"key": clave, "q": q[:100], "video_type": "film", "safesearch": "true", "per_page": 30})
                cache[q] = json.loads(http(u)).get("hits", [])
            except (ErrorHTTP, OSError, ValueError) as e:
                print(f"  Pixabay: {e}")
                return None
        op = []
        for v in cache[q]:
            arch = [f for f in v["videos"].values() if f.get("url") and (f.get("height") or 0) >= 720
                    and 0 < (f.get("size") or 0) < 90e6]
            if v["id"] in usados or not arch:
                continue
            grandes = [f for f in arch if f["height"] >= 1400]
            f = min(grandes, key=lambda f: f["height"]) if grandes else max(arch, key=lambda f: f["height"])
            op.append((f["height"] <= f["width"], v, f))       # primero los verticales
        if op:
            op.sort(key=lambda o: o[0])
            _, v, f = random.choice(op[:6])                    # varía entre los mejores
            usados.add(v["id"])
            return f["url"], v.get("user", "")
    return None


def _arbol(d, x, base, alto, rng, color):
    def rama(x0, y0, ang, largo, grosor):
        x1, y1 = x0 + math.cos(ang) * largo, y0 + math.sin(ang) * largo
        d.line([x0, y0, x1, y1], fill=color, width=max(int(grosor), 1))
        if grosor > 1.5:
            for _ in range(rng.choice([2, 2, 3])):
                rama(x1, y1, ang + rng.uniform(-0.75, 0.75), largo * rng.uniform(.6, .82), grosor * .62)
    rama(x, base, -math.pi / 2 + rng.uniform(-.1, .1), alto * .3, alto * .045)


def _casa(d, x, y, w, rng, color, luz):
    h = w * .7
    d.rectangle([x, y - h, x + w, y + 40], fill=color)
    d.polygon([(x - w * .1, y - h), (x + w / 2, y - h * 1.6), (x + w * 1.1, y - h)], fill=color)
    if luz:
        a, b = x + w * .32, y - h * .72
        d.rectangle([a, b, a + w * .2, b + w * .26], fill=(226, 150, 62, 255))
        d.line([a + w * .1, b, a + w * .1, b + w * .26], fill=color, width=5)
        d.line([a, b + w * .13, a + w * .2, b + w * .13], fill=color, width=5)


def _iglesia(d, x, y, w, color):
    d.rectangle([x, y - w * .9, x + w, y + 40], fill=color)
    for k in (0, .7):
        d.rectangle([x + w * k, y - w * 1.45, x + w * (k + .3), y], fill=color)
        d.polygon([(x + w * k, y - w * 1.45), (x + w * (k + .15), y - w * 1.8),
                   (x + w * (k + .3), y - w * 1.45)], fill=color)
    d.line([x + w * .5, y - w * .9, x + w * .5, y - w * 1.25], fill=color, width=10)
    d.line([x + w * .42, y - w * 1.13, x + w * .58, y - w * 1.13], fill=color, width=10)


def _mujer(d, x, y, h, pelo, vestido):
    """De espaldas: vestido claro y rasgado, pelo negro hasta la cintura."""
    P = lambda pts, c: d.polygon([(x + a * h, y - b * h) for a, b in pts], fill=c)
    P([(-.035, .84), (.035, .84), (.085, .79), (.075, .6), (.055, .53), (.1, .3), (.15, .03), (.11, .06), (.08, -.01),
       (.04, .05), (0, -.02), (-.05, .05), (-.09, 0), (-.12, .06), (-.15, .02), (-.1, .3), (-.055, .53),
       (-.075, .6), (-.085, .79)], vestido)
    for s in (-1, 1):
        P([(s * .07, .79), (s * .09, .77), (s * .125, .56), (s * .115, .38), (s * .097, .38), (s * .098, .56)], vestido)
    d.ellipse([x - h * .052, y - h, x + h * .052, y - h * .86], fill=pelo)
    P([(-.052, .93), (.052, .93), (.066, .75), (.058, .56), (.035, .5), (.02, .55), (0, .47), (-.025, .54),
       (-.045, .49), (-.062, .58), (-.066, .75)], pelo)


def escena_dibujada(i, consulta, carpeta, semilla):
    """Tres capas con paralaje + neblina. Se usa cuando no hay video de archivo."""
    rng = random.Random(f"{semilla}-{i}")
    q = consulta.lower()
    W = ANCHO + 240
    tonos = [((12, 20, 36), (62, 90, 114)), ((16, 15, 32), (86, 74, 112)), ((9, 24, 27), (56, 102, 97)),
             ((24, 11, 14), (116, 62, 55))]
    a, b = tonos[(semilla + i) % 4]
    g = np.linspace(0, 1, ALTO)[:, None, None] ** 1.3
    cielo = Image.fromarray((np.array(a) * (1 - g) + np.array(b) * g).repeat(W, 1).astype("uint8")).convert("RGBA")
    lx, ly, r = rng.randint(320, W - 320), rng.randint(360, 620), rng.randint(95, 150)
    halo = Image.new("RGBA", cielo.size, (0, 0, 0, 0))
    ImageDraw.Draw(halo).ellipse([lx - r * 2.2, ly - r * 2.2, lx + r * 2.2, ly + r * 2.2], fill=(205, 210, 190, 90))
    cielo.alpha_composite(halo.filter(ImageFilter.GaussianBlur(90)))
    luna = Image.new("RGBA", cielo.size, (0, 0, 0, 0))
    dl = ImageDraw.Draw(luna)
    dl.ellipse([lx - r, ly - r, lx + r, ly + r], fill=(222, 220, 196, 255))
    for _ in range(7):
        s, an, m = rng.uniform(.08, .24) * r, rng.uniform(0, 6.28), rng.uniform(0, .65) * r
        cx, cy = lx + math.cos(an) * m, ly + math.sin(an) * m
        dl.ellipse([cx - s, cy - s, cx + s, cy + s], fill=(196, 194, 172, 255))
    cielo.alpha_composite(luna.filter(ImageFilter.GaussianBlur(2)))

    def cerros(base, amp, color):
        im = Image.new("RGBA", (W, ALTO), (0, 0, 0, 0))
        f = [rng.uniform(0, 6) for _ in range(3)]
        ys = [base - amp * (math.sin(x / 210 + f[0]) + .5 * math.sin(x / 90 + f[1]) + .2 * math.sin(x / 34 + f[2]))
              for x in range(0, W + 10, 10)]
        ImageDraw.Draw(im).polygon([(0, ALTO), *zip(range(0, W + 10, 10), ys), (W, ALTO)], fill=color)
        return im
    lejos = tuple(int(c * .62) for c in b) + (255,)
    medio = tuple(int(c * .32) for c in b) + (255,)
    cerca = tuple(int(c * .10) for c in b) + (255,)
    cielo.alpha_composite(cerros(1180, 95, lejos))
    capa2 = cerros(1390, 32, medio)
    d2 = ImageDraw.Draw(capa2)
    if re.search(r"church|cross|cemetery|bell", q):
        _iglesia(d2, W / 2 - 190, 1420, 380, medio)
    elif re.search(r"house|village|window|street|town|room|door", q):
        for k in range(3):
            _casa(d2, 170 + k * 350 + rng.randint(-30, 30), 1430, rng.randint(210, 290), rng, medio, k == i % 3)
    else:
        for _ in range(6):
            _arbol(d2, rng.randint(0, W), 1430, rng.randint(480, 760), rng, medio)
    if re.search(r"river|water|lake|sea|ocean|ship", q):
        for k in range(60):
            y = rng.randint(1470, 1700)
            x = lx + rng.gauss(0, 60 + (y - 1470) * .5)
            l = rng.randint(20, 110)
            d2.line([x - l, y, x + l, y], fill=(*[min(c + 70, 255) for c in b], rng.randint(60, 170)), width=3)
    capa3 = cerros(1740, 22, cerca)
    d3 = ImageDraw.Draw(capa3)
    for x in (rng.randint(-30, 130), W - rng.randint(-30, 130)):
        _arbol(d3, x, 1790, rng.randint(1250, 1500), rng, cerca)
    if re.search(r"woman|ghost|figure|girl|shadow|person|man\b", q):
        _mujer(d3, W * rng.uniform(.42, .58), 1765, 520, cerca, tuple(min(int(c * 1.25) + 62, 255) for c in b) + (255,))
    nb = np.random.default_rng(semilla * 100 + i)
    ruido = Image.fromarray((nb.random((9, 14)) * 255).astype("uint8")).resize((2 * W, ALTO), Image.BICUBIC)
    al = np.asarray(ruido, "float32") / 255
    al = np.clip(al - .35, 0, 1) * np.clip((np.arange(ALTO)[:, None] - 1000) / 420, 0, 1) * 185
    nie = np.zeros((ALTO, 2 * W, 4), "uint8")
    nie[..., :3] = [min(int(c * 1.5) + 30, 255) for c in b]
    nie[..., 3] = al
    caps = []
    for n, im in zip("abcd", (cielo, capa2, Image.fromarray(nie), capa3)):
        p = carpeta / f"e{i}{n}.png"
        im.save(p, compress_level=1)
        caps.append(p)
    return caps


def armar_clip(i, consulta, dur, usados, creditos, carpeta, semilla):
    final, tmp = carpeta / f"clip{i:02d}.mp4", carpeta / f"tmp{i:02d}.mp4"
    cuadros = max(int(round(dur * FPS)), 1)
    cod = ["-frames:v", cuadros, "-r", FPS, "-c:v", "libx264", "-preset", "veryfast", "-crf", 18,
           "-pix_fmt", "yuv420p", "-an", tmp]
    hallado, fuente = buscar_pixabay(consulta, usados), "Pixabay"
    if not hallado:
        hallado, fuente = buscar_pexels(consulta, usados), "Pexels"
    if hallado:
        try:
            crudo = carpeta / f"crudo{i:02d}.mp4"
            crudo.write_bytes(http(hallado[0], espera=300))
            vf = (f"scale={ANCHO}:{ALTO}:force_original_aspect_ratio=increase,crop={ANCHO}:{ALTO},fps={FPS},"
                  "eq=brightness=-0.07:contrast=1.12:saturation=0.55,colorbalance=bs=0.06:gs=0.01:rh=-0.03,"
                  "vignette=PI/4,noise=alls=4:allf=t,setsar=1")
            ff("-stream_loop", -1, "-i", crudo, "-vf", vf, *cod)
            crudo.unlink()
            tmp.replace(final)
            if hallado[1]:
                creditos.append(f"{hallado[1]} / {fuente}")
            return final
        except (RuntimeError, OSError) as e:
            print(f"  clip {i}: {e}; uso escena dibujada")
    a, b, n, c = escena_dibujada(i, consulta, carpeta, semilla)
    s = 1 if i % 2 else -1
    ent = []
    for p in (a, b, n, c):
        ent += ["-loop", 1, "-framerate", FPS, "-i", p]
    x = lambda v: f"x='-120+{s * v}*(t-{dur / 2:.2f})':y=0"
    fc = (f"[0:v]crop={ANCHO}:{ALTO}:120:0[f];[f][1:v]overlay={x(5)}[g];"
          f"[g][2:v]overlay=x='-300+{-s * 26}*(t-{dur / 2:.2f})':y=0[h];[h][3:v]overlay={x(13)},"
          f"vignette=PI/4.6,noise=alls=4:allf=t,setsar=1[v]")
    ff(*ent, "-filter_complex", fc, "-map", "[v]", *cod)
    tmp.replace(final)
    for p in (a, b, n, c):
        p.unlink()
    return final


# --------------------------------------------------- 4. MÚSICA, TEXTO, MONTAJE
def musica(total, cortes, semilla):
    """Banda sonora original de terror, generada aquí: sin reclamos de derechos."""
    rng = np.random.default_rng(semilla)
    n = int(total * SR)
    t = np.arange(n) / SR
    seco, mojado = np.zeros((2, n)), np.zeros((2, n))
    clx = cortes[-3]                                   # inicio de la escena clave
    raiz = [36.7, 34.6, 38.9][semilla % 3]

    def poner(pista, seg, x, vol=1.0, pan=0.0):
        i = int(seg * SR)
        if i < 0:
            x, i = x[-i:], 0
        x = x[:max(n - i, 0)] * vol
        pista[0, i:i + len(x)] += x * math.sqrt((1 - pan) / 2)
        pista[1, i:i + len(x)] += x * math.sqrt((1 + pan) / 2)

    def filtro(x, bajo, alto):
        f = np.fft.rfftfreq(len(x), 1 / SR)
        return np.fft.irfft(np.fft.rfft(x) / (1 + (bajo / np.maximum(f, 1)) ** 4) / (1 + (f / alto) ** 4), len(x))

    def cuerda(frec, m, prof=.006, trem=0.0):
        """Sección de cuerdas: varias sierras desafinadas con vibrato lento."""
        tt, y = np.arange(m) / SR, np.zeros(m)
        for _ in range(4):
            fr = frec * (1 + rng.normal(0, .004) + prof * np.sin(2 * np.pi * rng.uniform(.15, .5) * tt + rng.uniform(0, 6)))
            fa = 2 * np.pi * np.cumsum(fr) / SR + rng.uniform(0, 6)
            y += sum(np.sin(h * fa) / h for h in range(1, 9) if h * frec < 9000)
        if trem:
            y *= .55 + .45 * np.sin(2 * np.pi * trem * tt) ** 2
        return y / 6

    # 1) Zumbido grave que respira
    dr = sum(v * np.sin(2 * np.pi * raiz * m * t + m) * (.65 + .35 * np.sin(2 * np.pi * b * t + 3 * m))
             for m, v, b in ((1, .5, .07), (1.012, .4, .05), (2, .4, .09), (2.03, .3, .06), (2.83, .22, .04), (4.24, .1, .08)))
    seco += dr * .34
    # 2) Racimo de cuerdas disonantes (semitonos y tritono) que crece hasta el clímax
    sube = np.interp(t, [0, 4, clx * .6, clx - .9, clx - .55, clx, clx + 1, total - 1.5, total],
                     [.08, .22, .5, 1.4, 0, 0, .5, .7, 0])
    for k, m in enumerate((4, 4.24, 5.66, 6, 8.48)):
        poner(seco, 0, filtro(cuerda(raiz * m, n), 90, 1500) * sube, .085, (-.7, .6, -.3, .4, 0)[k])
    # 3) Violines agudos temblando en el último tramo
    m0 = clx * .5
    k0 = int(m0 * SR)
    ag = np.interp(t[k0:], [m0, clx - .9, clx - .55, clx + .8, total - 2, total], [0, 1, 0, .25, .5, 0])
    for k, m in enumerate((24, 25.4, 33.9)):
        poner(mojado, m0, filtro(cuerda(raiz * m, n - k0, .012, 6.5 + k), 500, 5200) * ag, .05, (-.8, .8, .1)[k])
    # 4) Latido que se acelera hasta el clímax
    s = clx * .3
    while s < clx - .7:
        p = (s / clx - .3) / .7
        for d, v in ((0, 1), (.2, .65)):
            tt = np.arange(int(.32 * SR)) / SR
            poner(seco, s + d, np.sin(2 * np.pi * (46 * tt + 1.6 * (1 - np.exp(-tt * 40)))) * np.exp(-tt * 15), v * (.3 + .5 * p))
        s += 60 / (50 + 58 * p)
    # 5) Cajita de música desafinada, al principio y al final
    notas = (16, 19.03, 22.63, 21.36, 16.95, 19.03)
    for ini in (.5, cortes[-2] + .3):
        for k, m in enumerate(notas):
            tt = np.arange(int(2.6 * SR)) / SR
            f = raiz * m * (1 + rng.normal(0, .009))
            x = (np.sin(2 * np.pi * f * tt) + .35 * np.sin(2 * np.pi * 2.76 * f * tt) * np.exp(-tt * 5)) * np.exp(-tt * 2.4)
            poner(mojado, ini + k * .62 * (1 + .05 * k), x, .13, rng.uniform(-.6, .6))
    # 6) Soplos invertidos que desembocan en los cambios de escena, con golpe sordo
    for k, c in enumerate(cortes[1:-3]):
        if k % 2 == 0:
            tt = np.arange(int(1.7 * SR)) / SR
            x = filtro(rng.standard_normal(len(tt)), 250, 2600) * np.exp((tt - 1.7) * 3.2)
            x += .5 * np.sin(2 * np.pi * np.cumsum(180 + 170 * (tt / 1.7) ** 2) / SR) * np.exp((tt - 1.7) * 3.5)
            poner(mojado, c - 1.7, x, .3, rng.uniform(-.5, .5))
            tt = np.arange(int(2.2 * SR)) / SR
            poner(seco, c, np.sin(2 * np.pi * (36 * tt + 6 * (1 - np.exp(-tt * 9)))) * np.exp(-tt * 2.6), .55)
    # 7) Chirridos de metal en momentos sueltos
    for c in rng.uniform(total * .2, clx - 3, 4):
        tt = np.arange(int(2.3 * SR)) / SR
        gl = np.cumsum(1 + rng.uniform(-.12, .12) * tt / 2.3 + .01 * np.sin(2 * np.pi * 7 * tt)) / SR
        x = sum(np.sin(2 * np.pi * f * gl + rng.uniform(0, 6)) * rng.uniform(.3, 1) for f in rng.uniform(650, 3100, 7))
        poner(mojado, c, x * np.sin(np.pi * tt / 2.3) ** 2 * (.6 + .4 * np.sin(2 * np.pi * 23 * tt)), .045, rng.choice([-.9, .9]))
    # 8) Susurros: la propia narración al revés, convertida en puro aliento
    v = np.load(SALIDA / "seca.npy")[::-1]
    N, H = 2048, 512
    w = np.hanning(N)
    fr = np.fft.rfftfreq(N, 1 / SR)
    paso = (fr > 900) / (1 + (fr / 6500) ** 4)
    sus = np.zeros(n)
    for i in range(0, min(len(v), n) - N, H):
        E = abs(np.fft.rfft(v[i:i + N] * w)) * paso * np.sqrt(np.maximum(fr, 1) / 900)
        sus[i:i + N] += np.fft.irfft(E * np.exp(2j * np.pi * rng.random(len(E))), N) * w
    sus = sus / (abs(sus).max() + 1e-9) * np.interp(t, [0, 3, clx * .6, clx - 1.2, clx - .3, clx, total], [0, .3, .6, 1, 1, .4, .8])
    giro = .85 * np.sin(2 * np.pi * t / 7.3)
    mojado += np.stack([sus * np.sqrt((1 - giro) / 2), sus * np.sqrt((1 + giro) / 2)]) * .5
    # 9) Medio segundo de vacío y el golpe
    tt = np.arange(int(3.4 * SR)) / SR
    gr = sum(np.sin(2 * np.pi * np.cumsum(f * (1 - .16 * (1 - np.exp(-tt * 1.3))) * (1 + .012 * np.sin(2 * np.pi * 8 * tt + f))) / SR)
             for f in (740, 784, 1109, 1175, 1568, 1661, 2217)) / 7
    gr = np.tanh(gr * 3) * np.exp(-tt * 1.9) * np.minimum(1, tt / .008)
    bum = np.tanh(2.2 * np.sin(2 * np.pi * (31 * tt + 11 * (1 - np.exp(-tt * 11))))) * np.exp(-tt * 1.5)
    ras = filtro(rng.standard_normal(len(tt)), 120, 3500) * np.exp(-tt * 6)
    vacio = np.interp(t, [clx - .75, clx - .6, clx - .02, clx], [1, .04, .04, 1])
    seco, mojado = seco * vacio, mojado * vacio
    for pista, g in ((seco, 1), (mojado, .8)):
        poner(pista, clx - .02, gr, .42 * g)
        poner(pista, clx - .02, ras, .5 * g)
    poner(seco, clx - .02, bum, 1.15)
    m = seco + mojado * .55 + eco(mojado.sum(0) * .7, 3.6, semilla + 1, 3800) * .5
    m *= np.minimum(1, t / .25) * np.minimum(1, (total - t) / .9)
    m = np.tanh(m / np.percentile(abs(m), 99.95) * 1.1)
    sf.write(SALIDA / "musica.wav", (m * .85).T.astype("float32"), SR)


def hora(s):
    c = max(int(round(s * 100)), 0)
    return f"{c // 360000}:{c // 6000 % 60:02d}:{c // 100 % 60:02d}.{c % 100:02d}"


def subtitulos(titulo, fr, tiempos):
    ev = []
    for f, (a, b) in zip(fr, tiempos):
        pal = f.split()
        ps = [peso(p) for p in pal]
        ts = [a + (b - a) * sum(ps[:k]) / sum(ps) for k in range(len(pal) + 1)]
        k = 0
        while k < len(pal):
            j = k + 1
            while j < len(pal) and j - k < 4 and len(" ".join(pal[k:j + 1])) <= 17 and pal[j - 1][-1] not in ",;:":
                j += 1
            for w in range(k, j):
                txt = " ".join((r"{\c&H3C3CF0&}" + p.upper() + r"{\c&HFFFFFF&}") if z == w else p.upper()
                               for z, p in enumerate(pal[k:j], k))
                ev.append(f"Dialogue: 0,{hora(ts[w])},{hora(ts[w + 1])},S,,0,0,0,,{txt}")
            k = j
    tit = re.sub(r"[{}\\]", "", titulo).upper()
    ev.append(rf"Dialogue: 1,{hora(0)},{hora(3.2)},T,,0,0,0,,{{\fad(0,400)}}{tit}")
    est = ("Style: {n},Anton,{t},&H00FFFFFF,&H00FFFFFF,&H00000000,&H90000000,0,0,0,0,100,100,1,0,1,{b},3,{al},110,110,{mv},1\n")
    (SALIDA / "texto.ass").write_text(
        f"[Script Info]\nScriptType: v4.00+\nPlayResX: {ANCHO}\nPlayResY: {ALTO}\nWrapStyle: 0\n\n[V4+ Styles]\n"
        "Format: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,Italic,Underline,"
        "StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding\n"
        + est.format(n="S", t=132, b=8, al=2, mv=640) + est.format(n="T", t=150, b=7, al=8, mv=330)
        + "\n[Events]\nFormat: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text\n" + "\n".join(ev) + "\n",
        "utf-8")


def montar(historia, semilla):
    print("2) Voz")
    fr, tiempos, cortes, total = narrar(historia)
    print(f"   {total:.1f} s")
    print("3) Fondos")
    carpeta = SALIDA / "clips"
    carpeta.mkdir(exist_ok=True)
    usados, creditos, clips = set(), [], []
    # cortes en cuadros enteros para que imagen y voz no se separen
    cu = [round(c * FPS) for c in cortes]
    for i, e in enumerate(historia["escenas"]):
        clips.append(armar_clip(i, e["busqueda"], (cu[i + 1] - cu[i]) / FPS, usados, creditos, carpeta, semilla))
    (carpeta / "lista.txt").write_text("".join(f"file '{c.name}'\n" for c in clips))
    print("4) Montaje")
    musica(total, cortes, semilla)
    subtitulos(historia["titulo"], fr, tiempos)
    esc = lambda p: str(p).replace("\\", "/").replace(":", r"\:").replace("'", r"\'")
    af = ("[1:a]aresample=44100,highpass=f=60,equalizer=f=120:t=q:w=1:g=2.5,equalizer=f=3200:t=q:w=1:g=2,acompressor=threshold=0.12:ratio=3:attack=8:release=160:makeup=1.6,aformat=channel_layouts=stereo,asplit[v][k];"
          f"[2:a]aformat=channel_layouts=stereo,volume={VOLUMEN_MUSICA}[m];[m][k]sidechaincompress=threshold=0.05:ratio=3.2:attack=25:release=350[mm];"
          "[v][mm]amix=inputs=2:normalize=0:duration=longest[a]")
    # Volumen fijo (no automático): conserva los silencios y el golpe del clímax
    mez, tmp = SALIDA / "mezcla.wav", SALIDA / "tmp_final.mp4"
    ff("-i", SALIDA / "voz.wav", "-i", SALIDA / "musica.wav", "-filter_complex",
       af.replace("[1:a]", "[0:a]").replace("[2:a]", "[1:a]"), "-map", "[a]", "-c:a", "pcm_f32le", mez)
    med = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(mez), "-af", "ebur128", "-f", "null", "-"],
                         capture_output=True, text=True).stderr
    lufs = float(re.findall(r"I:\s+(-?[\d.]+) LUFS", med)[-1])
    ff("-f", "concat", "-i", carpeta / "lista.txt", "-i", mez,
       "-filter_complex", f"[0:v]ass='{esc(SALIDA / 'texto.ass')}':fontsdir='{esc(RAIZ / 'fuentes')}'[vv];"
       f"[1:a]volume={-14.5 - lufs:.2f}dB,alimiter=limit=0.84:attack=2:release=120:level=0,aresample=44100[a]",
       "-map", "[vv]", "-map", "[a]", "-t", f"{total:.3f}", "-c:v", "libx264", "-preset", "veryfast", "-crf", 23,
       "-maxrate", "9M", "-bufsize", "18M", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k",
       "-movflags", "+faststart", tmp)
    tmp.replace(SALIDA / "video.mp4")
    return sorted(set(creditos))


# -------------------------------------------------------------- 5. PUBLICACIÓN
def buffer(consulta, **variables):
    r = json.loads(http("https://api.buffer.com", {"query": consulta, "variables": variables},
                        {"Authorization": "Bearer " + os.environ["BUFFER_API_KEY"].strip()}))
    if r.get("errors"):
        raise RuntimeError("Buffer: " + "; ".join(e.get("message", "?") for e in r["errors"]))
    return r["data"]


def canal_tiktok():
    for org in buffer("query{account{organizations{id}}}")["account"]["organizations"]:
        cs = buffer("query($i:ChannelsInput!){channels(input:$i){id name service isDisconnected}}",
                    i={"organizationId": org["id"]})["channels"]
        for c in cs:
            if c["service"].lower() == "tiktok":
                if c["isDisconnected"]:
                    raise SystemExit("TikTok se desconectó de Buffer: entra a Buffer y vuelve a conectarlo.")
                return org["id"], c
    raise SystemExit("No hay cuenta de TikTok conectada en Buffer.")


def subir_video(org):
    datos = (SALIDA / "video.mp4").read_bytes()
    if len(datos) > 100 * 1024 * 1024:
        raise SystemExit("El video pesa más de 100 MB.")
    b64 = lambda s: base64.b64encode(s.encode()).decode()
    r = json.loads(http("https://uploads.buffer.com/uploads", datos, {
        "Authorization": "Bearer " + os.environ["BUFFER_API_KEY"].strip(), "Tus-Resumable": "1.0.0",
        "Content-Type": "application/offset+octet-stream", "Upload-Length": str(len(datos)),
        "Upload-Metadata": f"filename {b64('video.mp4')},organizationId {b64(org)}"}, 600, "POST"))
    espera = 5
    while r["status"] == "processing" and espera <= 320:
        time.sleep(min(espera, 60))
        espera *= 2
        d = buffer("query($i:AssetsInput!){assets(input:$i){edges{node{id status}}}}",
                   i={"organizationId": org, "ids": [r["id"]]})
        r["status"] = d["assets"]["edges"][0]["node"]["status"]
    if r["status"] != "ready":
        raise SystemExit(f"Buffer no pudo procesar el video ({r['status']}).")
    return r["id"]


def publicar(org, canal, texto, registrar):
    video = subir_video(org)
    m = """mutation($i:CreatePostInput!){createPost(input:$i){
             ...on PostActionSuccess{post{id}} ...on MutationError{message}}}"""
    # Nunca se reintenta: un corte de red aquí podría publicar dos veces
    try:
        r = buffer(m, i={"channelId": canal["id"], "text": texto, "schedulingType": "automatic", "mode": "shareNow",
                         "assets": [{"video": {"id": video}}], "metadata": {"tiktok": {"isAiGenerated": True}}})["createPost"]
    except (OSError, ValueError) as e:
        registrar("sin confirmar")
        raise SystemExit(f"Se cortó la conexión al publicar; revisa Buffer antes de repetir. {e}")
    if "post" not in r:
        raise SystemExit("Buffer rechazó la publicación: " + r.get("message", "?"))
    registrar("enviado", post=r["post"]["id"])
    for _ in range(20):
        time.sleep(15)
        try:
            p = buffer("query($i:PostInput!){post(input:$i){status error{message}}}", i={"id": r["post"]["id"]})["post"]
        except (RuntimeError, OSError):
            continue
        if p["status"] == "sent":
            registrar("publicado", publicado=datetime.now(timezone.utc).isoformat(timespec="minutes"))
            return print("   Publicado en TikTok")
        if p["status"] == "error":
            motivo = (p.get("error") or {}).get("message", "?")
            registrar("rechazado", motivo=motivo)
            raise SystemExit("TikTok no aceptó el video: " + motivo)
    print("   Buffer lo recibió y sigue enviándolo; revisa la app de Buffer")


def estadisticas():
    """Guarda en estadisticas.json el enlace y los números de cada publicación hecha con Buffer."""
    org, canal = canal_tiktok()
    q = """query($f:Int!,$a:String,$i:PostsInput!){posts(first:$f,after:$a,input:$i){
             edges{node{id text sentAt externalLink metricsUpdatedAt metrics{type name value}}}
             pageInfo{endCursor hasNextPage}}}"""
    lista, cursor = [], None
    desde = min((h["fecha"] for h in leer_historial()), default="")
    for _ in range(6):
        d = buffer(q, f=50, a=cursor, i={"organizationId": org, "filter": {"status": ["sent"], "channelIds": [canal["id"]]}})["posts"]
        for n in (e["node"] for e in d["edges"]):
            if (n["sentAt"] or "") < desde:      # solo los de este proyecto
                continue
            lista.append({"id": n["id"], "enviado": n["sentAt"], "enlace": n["externalLink"],
                          "texto": (n["text"] or "").split("\n")[0][:120], "medido": n["metricsUpdatedAt"],
                          "metricas": {m["type"]: m["value"] for m in n["metrics"] or []}})
        cursor = d["pageInfo"]["endCursor"]
        if not d["pageInfo"]["hasNextPage"]:
            break
    (RAIZ / "estadisticas.json").write_text(json.dumps(
        {"actualizado": datetime.now(timezone.utc).isoformat(timespec="minutes"), "publicaciones": lista},
        ensure_ascii=False, indent=1), "utf-8")
    print(f"{len(lista)} publicaciones; métricas: {sorted({k for p in lista for k in p['metricas']})}")


def main():
    ar = argparse.ArgumentParser()
    ar.add_argument("--historia")
    ar.add_argument("--estadisticas", action="store_true")
    op = ar.parse_args()
    if op.estadisticas:
        return estadisticas()
    # turno.py ya apartó el turno de esta corrida; aquí se completa ese registro
    corrida, todos = os.getenv("GITHUB_RUN_ID"), leer_historial()
    mio = next((h for h in todos if h.get("estado") == "proceso" and h.get("corrida") == corrida), {})
    historial = [h for h in todos if h is not mio]
    reg = {"fecha": datetime.now(timezone.utc).isoformat(timespec="minutes"), "programado": mio.get("programado"),
           "corrida": corrida}
    try:
        crear(op, historial, reg)
    except BaseException as e:
        # Deja anotado el fallo para el tablero (el tema queda libre para otro intento)
        if os.getenv("PUBLICAR", "no").lower() in ("si", "sí") and "estado" not in reg:
            reg.update(estado="fallo", motivo=str(e)[:200] or type(e).__name__)
            HISTORIAL.write_text(json.dumps(historial + [reg], ensure_ascii=False, indent=1), "utf-8")
        raise


def hacer_registro(historial, reg):
    def registrar(estado, **mas):
        reg.update(estado=estado, **mas)
        HISTORIAL.write_text(json.dumps(historial + [reg], ensure_ascii=False, indent=1), "utf-8")
    return registrar


def crear(op, historial, reg):
    SALIDA.mkdir(exist_ok=True)
    va = os.getenv("PUBLICAR", "no").lower() in ("si", "sí")
    faltan = [k for k, nec in (("GEMINI_API_KEY", not op.historia), ("BUFFER_API_KEY", va)) if nec and not os.getenv(k)]
    if faltan:
        raise SystemExit("Faltan estos secretos en GitHub: " + ", ".join(faltan))
    destino = canal_tiktok() if va else None      # falla temprano si algo no está conectado
    # Videos ya hechos (animados) que ocupan un turno: especiales.json
    esp = RAIZ / "especiales.json"
    listos = json.loads(esp.read_text("utf-8")) if esp.exists() else []
    especial = next((x for x in listos if va and reg["programado"] and x["programado"] == reg["programado"]), None)
    if especial:
        print("Especial: " + especial["titulo"])
        (SALIDA / "video.mp4").write_bytes((RAIZ / especial["video"]).read_bytes())
        reg.update(tipo="E", tema=None, titulo=especial["titulo"])
        return publicar(*destino, especial["texto"], hacer_registro(historial, reg))
    print("1) Historia")
    if op.historia:
        tipo, tema, historia = "H", None, validar(json.loads(Path(op.historia).read_text("utf-8")))
    else:
        tipo, tema = elegir_tema(historial)
        historia = escribir_historia(tipo, tema, historial)
    print("   " + historia["titulo"])
    reg.update(tipo=tipo, tema=tema, titulo=historia["titulo"])
    (SALIDA / "historia.json").write_text(json.dumps(historia, ensure_ascii=False, indent=1), "utf-8")
    creditos = montar(historia, len(historial) + 1)
    print(f"   Listo: {(SALIDA / 'video.mp4').stat().st_size / 1e6:.1f} MB")
    if not va:
        return print("5) Prueba: no se publicó nada")
    print("5) Publicación")
    # Buffer acepta máximo 5 hashtags en TikTok, contando los de la descripción
    fijos = [h for h in HASHTAGS_FIJOS.split() if tipo == "H" or h != "#honduras"]
    propios = ["#" + re.sub(r"\W", "", h) for h in historia["hashtags"] if re.sub(r"\W", "", h)]
    etiquetas = list({h.lower(): h for h in propios[:2] + fijos}.values())[:5]
    texto = f"{str(historia['descripcion']).replace('#', '')}\n\n{' '.join(etiquetas)}"
    if creditos:
        texto += "\n\nVideos: " + ", ".join(creditos[:6])
    publicar(*destino, texto[:2100], hacer_registro(historial, reg))


if __name__ == "__main__":
    main()
