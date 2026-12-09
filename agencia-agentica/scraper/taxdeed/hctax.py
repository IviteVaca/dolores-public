"""Scraper para Harris County Tax Office (hctax.net) — Tax Sale Listings.

Un solo GET trae las ~157 propiedades (HTML server-rendered, paginación client-side).
Por cada propiedad se puede consultar el detalle (owner, taxes, jurisdictions).
Requiere User-Agent de navegador (el default de requests da 403).
"""
import re
import time
import logging
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor, as_completed

import requests
from bs4 import BeautifulSoup

log = logging.getLogger(__name__)

BASE = "https://www.hctax.net"
LISTING_URL = f"{BASE}/Property/listings/taxsalelisting"
DETAIL_URL = f"{BASE}/property/listings/saledetail?account="

HEADERS = {
    "User-Agent": "agencia-vigia/1.0",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}

TIMEOUT = 30
DETAIL_WORKERS = 6
DETAIL_DELAY = 0.3


# ------------------------------------------------------------------ listado
def _texto(el):
    return el.get_text(strip=True) if el else ""


def _dinero(txt):
    """'658,287.00' -> 658287.0"""
    limpio = re.sub(r"[^\d.]", "", txt or "")
    try:
        return float(limpio) if limpio else None
    except ValueError:
        return None


def scrape_listado(session=None):
    """Descarga el listado principal y devuelve lista de dicts con los datos
    de cada propiedad + datos del modal 'View Details'."""
    s = session or _session()
    r = s.get(LISTING_URL, timeout=TIMEOUT)
    r.raise_for_status()
    soup = BeautifulSoup(r.text, "html.parser")

    fecha_txt = soup.find(string=re.compile(r"Sale Date:"))
    fecha_subasta = ""
    if fecha_txt:
        m = re.search(r"Sale Date:\s*(.+)", fecha_txt.strip())
        if m:
            try:
                fecha_subasta = datetime.strptime(m.group(1).strip(), "%B %d, %Y").strftime("%A %B %d, %Y")
            except ValueError:
                fecha_subasta = m.group(1).strip()

    buttons = soup.find_all("button", attrs={"data-target": re.compile(r"^#listing-")})
    propiedades = []

    for btn in buttons:
        card = btn
        while card and card.name != "li":
            card = card.parent
        if not card:
            continue

        account = _texto(card.select_one(".account strong"))
        address = _texto(card.select_one(".address"))
        city = _texto(card.select_one(".city"))
        state = _texto(card.select_one(".state"))
        zipcode = _texto(card.select_one(".zip"))
        full_address = f"{address}, {city} {state} {zipcode}".strip(", ")

        cause = _texto(card.select_one(".SuitNumber strong"))
        adjudged = _dinero(_texto(card.select_one(".adjudgedValue strong")))
        minbid = _dinero(_texto(card.select_one(".minBid strong")))

        status_div = card.select_one("[class*='Sale-small'], [class*='Sold-small'], "
                                     "[class*='Cancelled-small']")
        status = _texto(status_div) if status_div else ""

        modal_id = btn.get("data-target", "").lstrip("#")
        modal = soup.find(id=modal_id)
        modal_data = _parse_modal(modal) if modal else {}

        prop = {
            "Estado": "TX",
            "Condado": "Harris County Tax Sale",
            "AID": account,
            "Account": account,
            "Case Number": cause,
            "Cause": cause,
            "Parcel ID": account,
            "Property Address": full_address,
            "Opening Bid": f"${minbid:,.2f}" if minbid else "",
            "Assessed Value": f"${adjudged:,.2f}" if adjudged else "",
            "Fecha Subasta": fecha_subasta,
            "Hora Subasta": "",
            "URL": f"{BASE}/Property/listings/taxsalelisting",
            "URL_Detalle": f"{BASE}/property/listings/saledetail?account={account}",
            "Legal Description": modal_data.get("description", ""),
            "Estatus_sitio": status,
            "Precinct": modal_data.get("Precinct:", ""),
            "Sale_Number": modal_data.get("Sale#:", ""),
            "Sale_Type": modal_data.get("Type:", ""),
            "Judgment_Date": modal_data.get("Judgment:", ""),
            "Tax_Years": modal_data.get("Tax Years in Judgement:", ""),
            "HCAD_URL": modal_data.get("hcad_url", ""),
        }
        propiedades.append(prop)

    log.info("Harris County: %d propiedades en listado (fecha: %s)", len(propiedades), fecha_subasta)
    return propiedades


def _parse_modal(modal):
    data = {}
    for tr in modal.select("table tr"):
        tds = tr.find_all("td")
        if len(tds) >= 2:
            label = _texto(tds[0])
            value = _texto(tds[1])
            data[label] = value
    hcad_form = modal.select_one("form[action*=hcad]")
    if hcad_form:
        data["hcad_url"] = hcad_form.get("action", "")
    paragraphs = modal.select(".modal-body .row p")
    for p in paragraphs:
        txt = p.get_text(strip=True)
        if txt and txt != "Description" and len(txt) > 20:
            data["description"] = txt
            break
    return data


# ------------------------------------------------------------------ detalle
def scrape_detalle(account, session=None):
    """Descarga la página de detalle de una propiedad y devuelve dict con
    owner, taxes por año, total due, jurisdictions."""
    s = session or _session()
    url = f"{DETAIL_URL}{account}"
    r = s.get(url, timeout=TIMEOUT)
    r.raise_for_status()
    soup = BeautifulSoup(r.text, "html.parser")

    detalle = {"account": account}

    # Tabla principal: Account, Current As Of, Assessed Owner, Property Description
    tables = soup.find_all("table")
    for table in tables:
        headers = [th.get_text(strip=True) for th in table.find_all("th")]
        if "Account Number" in headers and "Assessed Owner" in headers:
            row = table.find_all("tr")
            if len(row) >= 2:
                cells = [td.get_text(strip=True) for td in row[1].find_all("td")]
                if len(cells) >= 4:
                    detalle["account_fmt"] = cells[0]
                    detalle["current_as_of"] = cells[1]
                    detalle["owner"] = cells[2]
                    detalle["property_desc"] = cells[3]

        if "Year" in headers and "Total Due" in headers:
            taxes = []
            for row in table.find_all("tr")[1:]:
                cells = [td.get_text(strip=True) for td in row.find_all("td")]
                if len(cells) >= 5:
                    taxes.append({
                        "year": cells[0],
                        "tax": cells[1],
                        "penalties": cells[2],
                        "collection_penalty": cells[3],
                        "total_due": cells[4],
                    })
                elif len(cells) == 1:
                    m = re.search(r"\$[\d,]+\.?\d*", cells[0])
                    if m:
                        detalle["total_due"] = m.group()
            detalle["taxes"] = taxes

    # Jurisdictions
    jur_heading = soup.find("h3", string=re.compile(r"Jurisdictions"))
    if jur_heading:
        jur_table = jur_heading.find_next("table")
        if jur_table:
            jurisdictions = []
            for row in jur_table.find_all("tr"):
                cells = [td.get_text(strip=True) for td in row.find_all("td")]
                if len(cells) >= 2:
                    jurisdictions.append({"code": cells[0], "name": cells[1]})
            detalle["jurisdictions"] = jurisdictions

    return detalle


# -------------------------------------------------------- detalle en paralelo
def scrape_detalles(propiedades, workers=DETAIL_WORKERS, delay=DETAIL_DELAY,
                    progreso=None, session=None):
    """Descarga el detalle de cada propiedad en paralelo.
    progreso: callable(i, total, account) para reportar avance.
    Devuelve {account: detalle_dict}."""
    s = session or _session()
    accounts = [p["Account"] for p in propiedades if p.get("Account")]
    resultados = {}
    errores = 0

    def _fetch(account):
        try:
            time.sleep(delay)
            return account, scrape_detalle(account, s)
        except Exception as e:
            log.warning("Error detalle %s: %s", account, e)
            return account, None

    with ThreadPoolExecutor(max_workers=workers) as pool:
        futuros = {pool.submit(_fetch, acc): acc for acc in accounts}
        for i, futuro in enumerate(as_completed(futuros), 1):
            acc, det = futuro.result()
            if det:
                resultados[acc] = det
            else:
                errores += 1
            if progreso:
                progreso(i, len(accounts), acc)

    log.info("Detalles: %d ok, %d errores de %d", len(resultados), errores, len(accounts))
    return resultados


def enriquecer_con_detalles(propiedades, detalles):
    """Agrega campos del detalle a cada propiedad (in-place)."""
    for p in propiedades:
        det = detalles.get(p.get("Account"))
        if not det:
            continue
        p["Owner"] = det.get("owner", "")
        p["Property_Description"] = det.get("property_desc", "")
        p["Total_Due"] = det.get("total_due", "")
        p["Tax_Years_Detail"] = det.get("taxes", [])
        p["Jurisdictions"] = det.get("jurisdictions", [])


# ------------------------------------------------------------------ sesión
def _session():
    s = requests.Session()
    s.headers.update(HEADERS)
    return s


# ------------------------------------------------------------------ main
def scrape_completo(con_detalles=True, workers=DETAIL_WORKERS, progreso=None):
    """Ejecuta el scraping completo: listado + detalles opcionales.
    Devuelve lista de propiedades enriquecidas."""
    s = _session()
    log.info("Descargando listado Harris County...")
    propiedades = scrape_listado(s)

    if con_detalles and propiedades:
        log.info("Descargando detalles de %d propiedades...", len(propiedades))
        detalles = scrape_detalles(propiedades, workers=workers,
                                   progreso=progreso, session=s)
        enriquecer_con_detalles(propiedades, detalles)

    return propiedades


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    props = scrape_completo(con_detalles=False)
    print(f"\n{'='*60}")
    print(f"Total propiedades: {len(props)}")
    for_sale = [p for p in props if p["Estatus_sitio"] == "For Sale"]
    cancelled = [p for p in props if p["Estatus_sitio"] == "Cancelled"]
    print(f"For Sale: {len(for_sale)}, Cancelled: {len(cancelled)}")
    if props:
        p = props[0]
        print(f"\nEjemplo:")
        for k, v in p.items():
            if v and k not in ("Tax_Years_Detail", "Jurisdictions"):
                print(f"  {k}: {v}")
