"""Piezas comunes de las fuentes. Cada fuente es un modulo con NOMBRE, ESTADO y leer(avisar) -> (propiedades, geo).

Formato de una propiedad (el que entiende el importador):
  condado, aid, estado, parcel_id, case_number, fecha_subasta (AAAA-MM-DD o None), opening_bid, assessed,
  estatus, estatus_detalle, dominio, datos {"Property Address", "Legal Description", "URL"}
Formato de geo: condado, aid, lon, lat, exacta, riesgo (opcional)

Reglas: se identifica el programa, se respeta robots.txt, se va despacio y no se intenta saltar bloqueos.
No se guardan nombres de duenos.
"""
import ssl
import time
import urllib.request
import urllib.robotparser
from pathlib import Path
from urllib.parse import urlsplit

AGENTE = "agencia-vigia/1.0"

# La verificacion de certificados queda activa. Algunos sitios no envian su certificado intermedio:
# se agrega aqui (archivos *.pem de esta carpeta) para completar la cadena hasta una raiz publica.
CONTEXTO = ssl.create_default_context()
for _pem in Path(__file__).parent.glob("*.pem"):
    CONTEXTO.load_verify_locations(cafile=str(_pem))


def permitido(url):
    base = urlsplit(url)
    robots = urllib.robotparser.RobotFileParser()
    try:
        with urllib.request.urlopen(urllib.request.Request(f"{base.scheme}://{base.netloc}/robots.txt", headers={"User-Agent": AGENTE}), timeout=15, context=CONTEXTO) as r:
            robots.parse(r.read(200_000).decode("utf-8", "ignore").splitlines())
    except Exception:
        return True  # sin robots.txt
    return robots.can_fetch(AGENTE, url)


def bajar(url, aceptar="*/*", pausa=0.5, intentos=3):
    if not permitido(url):
        raise RuntimeError(f"el sitio pide no leer {url} (robots.txt)")
    for i in range(intentos):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": AGENTE, "Accept": aceptar}), timeout=90, context=CONTEXTO) as r:
                datos = r.read()
            time.sleep(pausa)
            return datos
        except urllib.error.HTTPError as e:
            if e.code in (401, 403, 429):
                raise RuntimeError(f"el sitio no permite la lectura (HTTP {e.code}); no se insiste")
            if i == intentos - 1:
                raise
        except Exception:
            if i == intentos - 1:
                raise
        time.sleep(3 * (i + 1))


def numero(v):
    try:
        n = float(str(v).replace("$", "").replace(",", "").strip())
        return round(n, 2) if n > 0 else None
    except (TypeError, ValueError):
        return None
