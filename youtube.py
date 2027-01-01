"""Sube a YouTube (como Short) el mismo video que ya salió en TikTok. Va por la API oficial, sin Buffer.

Es independiente de TikTok: solo LEE historial.json y el video que guardó esa corrida. Su propio registro
(subidos.json) vive en la rama "youtube", así que nunca cambia los archivos que usa la otra automatización.

Usa tres secretos de GitHub: YT_CLIENT_ID, YT_CLIENT_SECRET y YT_REFRESH_TOKEN. Si falta alguno, no hace nada.
  python youtube.py              sube el video de esta corrida
  python youtube.py --comprobar  solo dice qué canal está conectado; no sube nada
"""
import json, os, re, sys, urllib.error, urllib.parse, urllib.request
from datetime import datetime, timezone
from pathlib import Path

RAIZ = Path(__file__).resolve().parent
SALIDA, SUBIDOS = RAIZ / "salida", RAIZ / "registro" / "subidos.json"
LLAVES = ("YT_CLIENT_ID", "YT_CLIENT_SECRET", "YT_REFRESH_TOKEN")
API = "https://www.googleapis.com"


def pedir(url, datos=None, cabeceras=None, metodo=None, espera=60):
    req = urllib.request.Request(url, data=datos, headers=cabeceras or {}, method=metodo)
    try:
        with urllib.request.urlopen(req, timeout=espera) as r:
            return r.headers, r.read()
    except urllib.error.HTTPError as e:
        cuerpo = e.read().decode("utf-8", "replace")
        try:
            j = json.loads(cuerpo)
            err = j.get("error")
            motivo = err.get("message") if isinstance(err, dict) else f"{err}: {j.get('error_description', '')}"
        except ValueError:
            motivo = cuerpo[:150]
        raise RuntimeError(f"YouTube respondió {e.code}: {motivo}") from None


def permiso():
    c, s, r = (os.environ[k].strip() for k in LLAVES)
    datos = urllib.parse.urlencode({"client_id": c, "client_secret": s, "refresh_token": r,
                                    "grant_type": "refresh_token"}).encode()
    return {"Authorization": "Bearer " + json.loads(pedir("https://oauth2.googleapis.com/token", datos)[1])["access_token"]}


def canal(aut):
    its = json.loads(pedir(API + "/youtube/v3/channels?part=snippet&mine=true", cabeceras=aut)[1]).get("items")
    if not its:
        raise RuntimeError("Esa cuenta de Google todavía no tiene un canal de YouTube.")
    return its[0]["snippet"]["title"]


def subir(aut, titulo, texto):
    limpio = lambda s: re.sub(r"[<>]", "", s).strip()
    ficha = {"snippet": {"title": limpio(titulo)[:100], "description": limpio(texto)[:4000] + "\n\n#shorts",
                         "categoryId": "24", "defaultLanguage": "es", "defaultAudioLanguage": "es"},
             "status": {"privacyStatus": "public", "selfDeclaredMadeForKids": False, "containsSyntheticMedia": True}}
    video = (SALIDA / "video.mp4").read_bytes()
    cab, _ = pedir(API + "/upload/youtube/v3/videos?uploadType=resumable&part=snippet,status",
                   json.dumps(ficha).encode(), {**aut, "Content-Type": "application/json; charset=UTF-8",
                                               "X-Upload-Content-Type": "video/mp4",
                                               "X-Upload-Content-Length": str(len(video))}, "POST")
    # Un solo envío, sin reintentos: así nunca sale repetido
    r = json.loads(pedir(cab["Location"], video, {**aut, "Content-Type": "video/mp4"}, "PUT", 900)[1])
    return r["id"], r.get("status", {}).get("privacyStatus")


def busca(corrida):
    """El video de esa corrida, solo si de verdad se publicó en TikTok."""
    h = json.loads((RAIZ / "historial.json").read_text("utf-8"))
    return next((x for x in h if x.get("corrida") == corrida and x.get("estado") in ("publicado", "enviado")), None)


def especial(titulo):
    """Copia el video animado a salida/ y devuelve su ficha."""
    # solo_youtube.json: videos que no van a TikTok
    e = next(x for f in ("especiales.json", "solo_youtube.json")
             for x in json.loads((RAIZ / f).read_text("utf-8")) if x["titulo"] == titulo)
    SALIDA.mkdir(exist_ok=True)
    (SALIDA / "video.mp4").write_bytes((RAIZ / e["video"]).read_bytes())
    return {"tipo": "E", "titulo": titulo, "texto": e["texto"]}


def descripcion(reg):
    if "texto" in reg:
        return reg["texto"]
    if reg.get("tipo") == "E":      # animado, ya trae su texto
        return next(x["texto"] for x in json.loads((RAIZ / "especiales.json").read_text("utf-8"))
                    if x["programado"] == reg["programado"])
    h = json.loads((SALIDA / "historia.json").read_text("utf-8"))
    et = ["#" + re.sub(r"\W", "", x) for x in h["hashtags"]][:2] + ["#terror", "#leyendas", "#misterio"]
    return h["descripcion"].replace("#", "") + "\n\n" + " ".join(dict.fromkeys(x for x in et if len(x) > 1))


def main():
    if not all(os.getenv(k, "").strip() for k in LLAVES):
        return print("YouTube: todavía no está conectado (faltan secretos)")
    if "--toca" in sys.argv:
        with open(os.environ["GITHUB_OUTPUT"], "a") as f:
            f.write(f"toca={'si' if busca(os.environ['CORRIDA']) else 'no'}\n")
        return
    if "--comprobar" in sys.argv:
        return print("YouTube conectado al canal:", canal(permiso()))
    animado = os.getenv("ANIMADO", "").strip()      # a mano: un video de especiales.json, por su título
    corrida = "animado: " + animado if animado else os.environ["CORRIDA"]
    subidos = json.loads(SUBIDOS.read_text("utf-8")) if SUBIDOS.exists() else []
    reg = especial(animado) if animado else busca(corrida)
    if not reg or any(x["corrida"] == corrida or (x["titulo"] == reg["titulo"] and "id" in x) for x in subidos):
        return print("YouTube: nada que subir en esta corrida")
    nuevo = {"corrida": corrida, "titulo": reg["titulo"], "fecha": datetime.now(timezone.utc).isoformat(timespec="minutes")}
    try:
        nuevo["id"], nuevo["visible"] = subir(permiso(), reg["titulo"], descripcion(reg))
        print(f"YouTube: https://youtube.com/shorts/{nuevo['id']} ({nuevo['visible']})")
    except Exception as e:
        nuevo["error"] = str(e)[:200]
    SUBIDOS.parent.mkdir(exist_ok=True)
    SUBIDOS.write_text(json.dumps(subidos + [nuevo], ensure_ascii=False, indent=1), "utf-8")
    if "error" in nuevo:
        raise SystemExit("YouTube falló: " + nuevo["error"])


if __name__ == "__main__":
    main()
