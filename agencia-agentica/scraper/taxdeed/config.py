import os as _os
import sys as _sys

def _base():
    """Directorio donde viven los datos (junto al .exe o la raiz del proyecto)."""
    if _os.environ.get("TAXDEED_DATA_DIR"):      # contenedor: carpeta de datos montada
        return _os.environ["TAXDEED_DATA_DIR"]
    if getattr(_sys, 'frozen', False):
        return _os.path.dirname(_sys.executable)
    return _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))

BASE_DIR = _base()

def ruta(nombre):
    """Ruta absoluta a un archivo de datos."""
    return _os.path.join(BASE_DIR, nombre)

# ------- credenciales -------
USUARIO = _os.environ.get("RA_USER", "")
PASSWORD = _os.environ.get("RA_PASS", "")

# ------- archivos -------
MAPA_CSV = _os.environ.get("TAXDEED_MAPA_CSV") or ruta("mapa_condados.csv")
LIBRO = ruta("taxdeed_busquedas.xlsx")
DB = ruta("taxdeed.db")                 # base de datos con todas las propiedades
FAVORITAS = ruta("favoritas.json")
MAPA_HTML = ruta("mapa_taxdeed.html")   # el mapa queda guardado aca (no en temporales)
FICHAS_DIR = ruta("fichas")             # fichas tecnicas para clientes

# ---- fotos de las propiedades ----
# Street View (foto de la fachada) necesita una llave gratuita de Google;
# Mapillary, un token gratuito. Sin ninguna de las dos se usa la foto aerea
# de Esri, que es gratis y no necesita llave.
STREETVIEW_KEY_FILE = ruta("streetview_key.txt")    # o variable GOOGLE_STREETVIEW_KEY
MAPILLARY_TOKEN_FILE = ruta("mapillary_token.txt")  # o variable MAPILLARY_TOKEN
MAPILLARY_RADIO = 60           # metros a la redonda donde buscar la foto de calle
FOTO_ANCHO, FOTO_ALTO = 640, 420
FOTO_AEREA_GRADOS = 0.00045    # medio lado de la foto aerea (~50 m)

# ---- FEMA (riesgo de inundacion, publico y gratis) ----
FEMA_CACHE = ruta("fema_cache.sqlite")
FEMA_WORKERS = 6
# En zona de riesgo alto o moderado la propiedad solo sirve si la oferta esta al
# menos este % por debajo del Assessed Value: (Assessed - Oferta) / Assessed
MARGEN_MIN_RIESGO = 30

# ------- scraping -------
PATRON = ".realtaxdeed.com"     # patron de dominio para TAX DEED
PATRONES = (PATRON, ".sheriffsaleauctions.com", ".realforeclose.com")
SIN_LOGIN = (".sheriffsaleauctions.com", ".realforeclose.com")
CHROME_VERSION = None      # None = se detecta la version de Chrome/Opera instalada
NAVEGADOR = "chrome"       # "chrome" o "opera" (Opera GX tiene VPN integrada)
N_NAVEGADORES = 3          # valor por defecto si no se puede medir la RAM
MAX_NAVEGADORES = 12       # tope del selector en la GUI
MB_POR_NAVEGADOR = 500     # RAM que usa cada Chrome (medido ~460 MB)
RESERVA_GB = 1.5           # RAM que se deja libre para el sistema
PAGE_TIMEOUT = 45               # seg. max de carga antes de cortar (anti-cuelgue)
WORKERS_HTTP = 6                # hilos de requests por navegador (Fase 2)
AFIRMATIVOS = ("i agree", "i accept", "accept", "agree", "continue", "proceed", "ok", "yes")

# ------- columnas -------
CAMPOS = ["Estado", "Condado", "AID", "Case Number", "Case Type", "Opening Bid",
          "Assessed Value", "Parcel ID", "Certificate Number", "Property Address",
          "Legal Description", "Fecha Subasta", "Hora Subasta", "URL"]
