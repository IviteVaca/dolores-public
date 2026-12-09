"""Riesgo de inundacion con datos publicos de FEMA (gratis, sin token).

1. Direccion -> coordenadas: geocodificador del Census (publico) y, si no la
   encuentra, el de Esri (World Geocoder).
2. Coordenadas -> zona de inundacion: capa NFHL "Flood Hazard Zones" de FEMA.
3. Zona -> riesgo: imposible construir / alto / moderado / bajo / sin datos.

Lo consultado queda en fema_cache.sqlite (solo la zona, no las coordenadas).
"""
import json
import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor

import requests

from . import config
from .utils import log

CENSUS = "https://geocoding.geo.census.gov/geocoder/locations/onelineaddress"
ESRI = "https://geocode.arcgis.com/arcgis/rest/services/World/GeocodeServer/findAddressCandidates"
NFHL = "https://hazards.fema.gov/arcgis/rest/services/public/NFHL/MapServer/28/query"

IMPOSIBLE, ALTO, MODERADO, BAJO, SIN_DATOS = ("Imposible construir", "Alto", "Moderado",
                                               "Bajo", "Sin datos")
ZONAS_ALTAS = {"A", "AE", "AH", "AO", "AR", "A99", "V", "VE"}
_lock = threading.Lock()
# Coordenadas: las del Census son datos publicos y se guardan en disco; las de Esri
# solo se mantienen en memoria mientras el programa esta abierto (asi lo pide su licencia).
_coords_mem = {}
_sesion = threading.local()


def _http():
    if not hasattr(_sesion, "s"):
        _sesion.s = requests.Session()
        _sesion.s.headers["User-Agent"] = "TaxDeedScraper/1.0"
    return _sesion.s


# ---------------------------------------------------------------- clasificacion
def clasificar(zona, subtipo):
    """Traduce la zona FEMA a un nivel de riesgo."""
    zona = (zona or "").upper().strip()
    sub = (subtipo or "").upper()
    if "FLOODWAY" in sub or zona == "OPEN WATER":
        return IMPOSIBLE        # cauce de inundacion o agua: practicamente no se puede construir
    if zona in ZONAS_ALTAS:
        return ALTO             # 1% anual o mas (zona especial de inundacion, seguro obligatorio)
    if zona == "X" and ("0.2 PCT" in sub or "LEVEE" in sub):
        return MODERADO         # 0.2% anual, o protegida por dique
    if zona == "X":
        return BAJO             # riesgo minimo
    return SIN_DATOS            # D (no estudiada), sin mapa, o no se ubico


# ---------------------------------------------------------------- geocodificar
def geocodificar(direccion):
    """-> (lon, lat, fuente, exacta) o None."""
    if not direccion:
        return None
    try:
        js = _http().get(CENSUS, params={"address": direccion, "benchmark": "Public_AR_Current",
                                         "format": "json"}, timeout=30).json()
        m = js["result"]["addressMatches"]
        if m:
            c = m[0]["coordinates"]
            return c["x"], c["y"], "census", True
    except Exception as e:
        log(f"  [fema] census: {e}")
    try:
        js = _http().get(ESRI, params={"SingleLine": direccion, "f": "json", "maxLocations": 1,
                                       "outFields": "Addr_type,Score"}, timeout=30).json()
        c = (js.get("candidates") or [None])[0]
        if c and c.get("score", 0) >= 85:
            exacta = c.get("attributes", {}).get("Addr_type") in ("PointAddress", "Subaddress")
            return c["location"]["x"], c["location"]["y"], "esri", exacta
    except Exception as e:
        log(f"  [fema] esri: {e}")
    return None


def zona_en(lon, lat):
    """-> dict con FLD_ZONE, ZONE_SUBTY, SFHA_TF, STATIC_BFE (o {} si no hay mapa)."""
    js = _http().get(NFHL, params={
        "geometry": f"{lon},{lat}", "geometryType": "esriGeometryPoint", "inSR": 4326,
        "spatialRel": "esriSpatialRelIntersects",
        "outFields": "FLD_ZONE,ZONE_SUBTY,SFHA_TF,STATIC_BFE",
        "returnGeometry": "false", "f": "json"}, timeout=40).json()
    if "error" in js:
        raise RuntimeError(js["error"].get("message", "error FEMA"))
    feats = js.get("features") or []
    return feats[0]["attributes"] if feats else {}


# ---------------------------------------------------------------- cache
def _con():
    con = sqlite3.connect(config.FEMA_CACHE, timeout=30)
    con.execute("CREATE TABLE IF NOT EXISTS zonas (clave TEXT PRIMARY KEY, datos TEXT, "
                "cuando TEXT)")
    con.execute("CREATE TABLE IF NOT EXISTS coords (clave TEXT PRIMARY KEY, lon REAL, lat REAL, "
                "exacta INTEGER, cuando TEXT)")
    return con


def coordenadas(fila, buscar=True):
    """(lon, lat, exacta) de una propiedad, o None. Usa lo guardado; si no esta y
    buscar=True, geocodifica la direccion."""
    clave = _clave(fila)
    if clave in _coords_mem:
        return _coords_mem[clave]
    with _lock, _con() as con:
        f = con.execute("SELECT lon, lat, exacta FROM coords WHERE clave=?", (clave,)).fetchone()
    if f:
        _coords_mem[clave] = (f[0], f[1], bool(f[2]))
        return _coords_mem[clave]
    if not buscar:
        return None
    geo = geocodificar(_direccion(fila))
    if not geo:
        return None
    lon, lat, fuente, exacta = geo
    _coords_mem[clave] = (lon, lat, exacta)
    if fuente == "census":
        with _lock, _con() as con:
            con.execute("INSERT OR REPLACE INTO coords VALUES (?,?,?,?,datetime('now'))",
                        (clave, lon, lat, int(exacta)))
    return _coords_mem[clave]


def ubicar_varias(filas, progreso=None, control=None):
    """Busca las coordenadas que falten, en paralelo. Deja fila['_xy'] = (lon, lat, exacta)."""
    pendientes = [r for r in filas if "_xy" not in r]
    total, hechas = len(pendientes), [0]

    def una(fila):
        if control and control.detenido:
            return
        fila["_xy"] = coordenadas(fila)
        with _lock:
            hechas[0] += 1
            n = hechas[0]
        if progreso:
            try:
                progreso(n, total)
            except Exception:
                pass

    with ThreadPoolExecutor(max_workers=config.FEMA_WORKERS) as ex:
        list(ex.map(una, pendientes))
    return sum(1 for r in filas if r.get("_xy"))


def _direccion(fila):
    return (fila.get("Property Address") or "").strip()


def _clave(fila):
    return f'{fila.get("Estado")}|{fila.get("Condado")}|{fila.get("Parcel ID")}|' \
           f'{fila.get("Property Address")}'


def _leer(clave):
    with _lock, _con() as con:
        f = con.execute("SELECT datos FROM zonas WHERE clave=?", (clave,)).fetchone()
    return json.loads(f[0]) if f else None


def _guardar(clave, datos):
    with _lock, _con() as con:
        con.execute("INSERT OR REPLACE INTO zonas VALUES (?,?,datetime('now'))",
                    (clave, json.dumps(datos, ensure_ascii=False)))


# ---------------------------------------------------------------- consulta
def consultar(fila, forzar=False):
    """-> {'riesgo', 'zona', 'subtipo', 'sfha', 'bfe', 'ubicacion', '_estatus'}"""
    clave = _clave(fila)
    if not forzar:
        guardado = _leer(clave)
        if guardado:
            return guardado
    direccion = _direccion(fila)
    if not direccion:
        datos = {"_estatus": "sin direccion", "riesgo": SIN_DATOS, "zona": "", "subtipo": "",
                 "ubicacion": "sin direccion"}
        _guardar(clave, datos)
        return datos
    try:
        geo = geocodificar(direccion)
        if not geo:
            datos = {"_estatus": "no ubicada", "riesgo": SIN_DATOS, "zona": "", "subtipo": "",
                     "ubicacion": "no se encontro la direccion"}
            _guardar(clave, datos)
            return datos
        lon, lat, fuente, exacta = geo
        attrs = zona_en(lon, lat)
    except Exception as e:
        log(f"  [fema] {direccion}: {e}")
        return {"_estatus": "error", "riesgo": SIN_DATOS, "zona": "", "subtipo": "",
                "ubicacion": str(e)[:80]}                 # no se guarda: se reintenta luego
    zona, sub = attrs.get("FLD_ZONE") or "", attrs.get("ZONE_SUBTY") or ""
    datos = {"_estatus": "ok" if attrs else "sin mapa",
             "riesgo": clasificar(zona, sub) if attrs else SIN_DATOS,
             "zona": zona, "subtipo": sub, "sfha": attrs.get("SFHA_TF", ""),
             "bfe": attrs.get("STATIC_BFE") if (attrs.get("STATIC_BFE") or -9999) > -9999 else "",
             "ubicacion": ("exacta" if exacta else "aproximada (calle)") + f" - {fuente}"}
    _guardar(clave, datos)
    return datos


def consultar_varias(filas, progreso=None, control=None, forzar=False):
    """Consulta en paralelo; pega el resultado en fila['_fema'].
    progreso(hechas, total) se llama por cada una. control: Control (para Parar)."""
    total, hechas = len(filas), [0]

    def una(fila):
        if control and control.detenido:
            return
        fila["_fema"] = consultar(fila, forzar)
        with _lock:
            hechas[0] += 1
            n = hechas[0]
        if progreso:
            try:
                progreso(n, total)
            except Exception:
                pass

    with ThreadPoolExecutor(max_workers=config.FEMA_WORKERS) as ex:
        list(ex.map(una, filas))


def usar_cache(filas):
    """Pega lo que ya este en cache, sin consultar."""
    n = 0
    for r in filas:
        if "_fema" not in r:
            d = _leer(_clave(r))
            if d:
                r["_fema"] = d
                n += 1
    return n
