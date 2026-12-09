"""Texas: portal publico de Linebarger (taxsales.lgbs.com), unos 96 condados.

Su aviso: se vende "tal como esta"; direcciones y ubicacion pueden no ser exactas; los montos son estimados.
Harris se omite porque ya se lee de su sitio oficial (hctax.net).
"""
import json

from .comun import bajar, numero

CLAVE, NOMBRE, ESTADO = "lgbs", "Texas · Linebarger (taxsales.lgbs.com)", "TX"
API = "https://taxsales.lgbs.com/api/property_sales/?limit=500&state=TX&sale_type={}"
TIPOS = ("SALE", "RESALE", "STRUCK+OFF", "FUTURE+SALE")
OMITIR = {"HARRIS COUNTY"}


def _estatus(r):
    if "cancel" in (r.get("status") or "").lower():
        return "Cancelada"
    return {"SALE": "Activa", "RESALE": "Activa", "STRUCK OFF": "Sin postor", "FUTURE SALE": "Futura"}.get(r.get("sale_type"), "Activa")


def leer(avisar=print, solo=None):
    """solo: nombres de condado como quedan en la base ('Dallas (LGBS)'); None = todos."""
    props, geo = {}, {}
    for n, tipo in enumerate(TIPOS):
        avisar(f"Leyendo Texas: {tipo.replace('+', ' ').lower()}", 15 + n * 12)
        url = API.format(tipo)
        while url:
            d = json.loads(bajar(url.replace("http://", "https://"), "application/json"))
            for r in d["results"]:
                if r.get("state") != "TX" or r.get("county") in OMITIR:
                    continue
                condado = r["county"].replace(" COUNTY", "").title() + " (LGBS)"
                if solo and condado not in solo:
                    continue
                aid = str(r.get("account_nbr") or r["uid"]).strip()
                direccion = ", ".join(x for x in (r.get("prop_address_one"), r.get("prop_city"), f"TX {r.get('prop_zipcode') or ''}".strip()) if x)
                programada = r.get("sale_type") in ("SALE", "RESALE")
                props[(condado, aid)] = {
                    "condado": condado, "aid": aid, "estado": "TX", "parcel_id": r.get("account_nbr"), "case_number": r.get("cause_nbr"),
                    "fecha_subasta": r.get("sale_date_only") if programada else None, "opening_bid": numero(r.get("minimum_bid")),
                    "assessed": numero(r.get("value")), "estatus": _estatus(r), "estatus_detalle": r.get("status"), "dominio": "taxsales.lgbs.com",
                    "datos": {"Property Address": direccion if r.get("prop_address_one") else "", "Legal Description": r.get("sale_notes") or "",
                              "URL": "https://taxsales.lgbs.com/map"}}
                punto = (r.get("geometry") or {}).get("coordinates")
                if punto and punto[0] and punto[1]:
                    geo[(condado, aid)] = {"condado": condado, "aid": aid, "lon": punto[0], "lat": punto[1], "exacta": False}
            url = d.get("next")
    return list(props.values()), list(geo.values())
