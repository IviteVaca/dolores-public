import csv
from . import config

SITIOS_EXTRA = [
    {"Estado": "TX", "Condado": "Harris County Tax Sale", "Dominio": "hctax.net",
     "URL": "https://www.hctax.net/Property/listings/taxsalelisting"},
]


def cargar_sitios():
    """Lee el mapa de condados y devuelve los sitios de tax deed."""
    with open(config.MAPA_CSV, encoding="utf-8-sig") as f:
        sitios = [s for s in csv.DictReader(f)
                  if any(p in s["Dominio"] for p in config.PATRONES)]
    sitios.extend(SITIOS_EXTRA)
    return sitios


def sin_login(origin):
    return any(p in origin for p in config.SIN_LOGIN)
