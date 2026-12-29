"""Decide si toca crear un video y aparta el turno antes de crearlo, para no publicarlo dos veces.

Los horarios son las líneas `- cron: "minuto hora * * *"` de .github/workflows/terror.yml (UTC).
"""
import json, os, re
from datetime import datetime, timedelta, timezone
from pathlib import Path

RAIZ = Path(__file__).resolve().parent
VENTANA = timedelta(minutes=140)     # hasta cuándo se puede recuperar un turno atrasado
INTENTOS = 2                         # si falla antes de publicar, se intenta una vez más


def pendiente(historial, yml, ahora):
    turnos = []
    for m, h in re.findall(r'^\s*- cron: "(\d+) (\d+) \* \* \*"', yml, re.M):
        t = ahora.replace(hour=int(h), minute=int(m), second=0, microsecond=0)
        turnos.append(t if t <= ahora else t - timedelta(days=1))
    for t in sorted(turnos, reverse=True):
        if ahora - t > VENTANA:
            break
        k = t.isoformat(timespec="minutes")
        previos = [x.get("estado") for x in historial if x.get("programado") == k]
        if all(e == "fallo" for e in previos) and len(previos) < INTENTOS:
            return k
    return None


def main():
    arch = RAIZ / "historial.json"
    historial = json.loads(arch.read_text("utf-8"))
    ahora = datetime.now(timezone.utc)
    corrida = os.environ["GITHUB_RUN_ID"]
    # "turno" lo manda el reloj externo (cron-job.org): cuenta igual que el horario de GitHub
    horario = os.environ["GITHUB_EVENT_NAME"] == "schedule" or os.getenv("PUBLICAR") == "turno"
    publicar = horario or os.getenv("PUBLICAR") == "si"
    turno = pendiente(historial, (RAIZ / ".github/workflows/terror.yml").read_text("utf-8"), ahora) if publicar else None
    hacer = not (horario and not turno) and not (publicar and any(x.get("corrida") == corrida for x in historial))
    if hacer and publicar:
        historial.append({"fecha": ahora.isoformat(timespec="minutes"), "programado": turno, "corrida": corrida,
                          "estado": "proceso"})
        arch.write_text(json.dumps(historial, ensure_ascii=False, indent=1), "utf-8")
    print("Turno:", turno, "| crear video:", hacer)
    with open(os.environ["GITHUB_OUTPUT"], "a") as f:
        f.write(f"hacer={'si' if hacer else 'no'}\n")


if __name__ == "__main__":
    main()
