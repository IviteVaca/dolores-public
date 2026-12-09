"""Georgia, Gwinnett County: lista oficial en PDF del Tax Commissioner.

El monto publicado es lo adeudado (referencia de la oferta inicial). En Georgia el dueno puede redimir despues de la venta.
No se guarda el nombre del dueno que trae la lista.
"""
import io
import re
from datetime import datetime

from .comun import bajar, numero

CLAVE, NOMBRE, ESTADO = "gwinnett", "Georgia · Gwinnett County (lista oficial)", "GA"
PAGINA = "https://www.gwinnetttaxcommissioner.com/property-tax/delinquent_tax/tax-liens-tax-sales"
# PIN (R5011 067) ... situs ... $monto; la situs empieza en el numero o en el nombre de la calle
FILA = re.compile(r"^(R\d{4}[A-Z]?\s?\d{3})\s+(.+?)\s+\$([\d,]+\.\d{2})\s*$")
CALLE = re.compile(r"(\d{1,6}\s+[A-Z0-9' ]+?|[A-Z]+(?: [A-Z]+)?)\s+(?:CT|DR|RD|ST|AVE|LN|WAY|PKWY|PL|CIR|TRL|BLVD|HWY|TER|PT|WALK|RUN|XING|CV|PASS)\b.*$")


def leer(avisar=print):
    from pypdf import PdfReader

    avisar("Leyendo la lista de Gwinnett (Georgia)", 20)
    pagina = bajar(PAGINA, "text/html").decode("utf-8", "ignore")
    enlaces = re.findall(r'href="(/documents/[^"]*tax-sale[^"]*list[^"]*)"', pagina, re.I)
    if not enlaces:
        raise RuntimeError("la pagina de Gwinnett no tiene hoy una lista de venta publicada")
    url = "https://www.gwinnetttaxcommissioner.com" + enlaces[0].replace("&amp;", "&")
    texto = "\n".join(p.extract_text() or "" for p in PdfReader(io.BytesIO(bajar(url))).pages)
    fecha = None
    m = re.search(r"([A-Z][a-z]+ \d{1,2}, \d{4})", texto)
    if m:
        fecha = datetime.strptime(m.group(1), "%B %d, %Y").date().isoformat()
    props = {}
    for linea in texto.splitlines():
        f = FILA.match(linea.strip())
        if not f:
            continue
        pin, resto, monto = f.groups()
        calle = re.search(r"\d{1,6}\s+[A-Z].*$", resto) or CALLE.search(resto)
        direccion = f"{calle.group(0).strip()}, Gwinnett, GA" if calle else ""
        props[pin] = {"condado": "Gwinnett (GA)", "aid": pin.replace(" ", ""), "estado": "GA", "parcel_id": pin, "case_number": None, "fecha_subasta": fecha,
                      "opening_bid": numero(monto), "assessed": None, "estatus": "Activa", "estatus_detalle": "monto adeudado publicado", "dominio": "gwinnetttaxcommissioner.com",
                      "datos": {"Property Address": direccion, "Legal Description": "", "URL": PAGINA}}
    if not props:
        raise RuntimeError("no se reconocieron filas en la lista: pudo cambiar el formato")
    return list(props.values()), []
