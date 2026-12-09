import threading
from urllib.parse import urlparse
from bs4 import BeautifulSoup

_log_lock = threading.Lock()


def log(*a):
    with _log_lock:
        print(*a)


def origin_de(url):
    p = urlparse(url)
    return f"{p.scheme}://{p.netloc}"


def sesion_muerta(e):
    m = str(e).lower()
    return any(k in m for k in ("invalid session id", "no such window",
                                "target window already closed", "web view not found",
                                "not connected to devtools", "disconnected"))


# Texas nombra distinto los mismos campos que Florida
EQUIVALENTES = {"Cause Number": "Case Number", "Adjudged Value": "Assessed Value",
                "Est. Min. Bid": "Opening Bid", "Account Number": "Parcel ID",
                "Sale Type": "Case Type"}


def parse_lista(html, origin):
    """{aid: fila} con los datos que la lista del dia muestra en cada propiedad
    (Texas sin login: la ficha de detalle pide cuenta, la lista no)."""
    soup = BeautifulSoup(html, "lxml")
    out = {}
    for it in soup.select("div.AUCTION_ITEM[aid]"):
        aid = it["aid"]
        d = {"AID": aid,
             "URL": f"{origin}/index.cfm?zaction=auction&zmethod=details&AID={aid}&bypassPage=1"}
        for tr in it.select("table.ad_tab tr"):
            th, td = tr.select_one("th.AD_LBL"), tr.select_one("td.AD_DTA")
            if not th or not td:
                continue
            et = th.get_text(strip=True).rstrip(":").strip()
            et = EQUIVALENTES.get(et, et)
            val = td.get_text(" ", strip=True)
            if et:
                d[et] = val
            elif val:
                d["Property Address"] = (d.get("Property Address", "") + ", " + val).strip(", ")
        out[aid] = d
    return out


def parse_bdtab(html, aid, url):
    """Extrae la tabla de detalle (table.bdTab) de la ficha de una propiedad."""
    soup = BeautifulSoup(html, "lxml")
    d = {"AID": aid, "URL": url}
    tab = soup.select_one("table.bdTab")
    if not tab:
        return None
    for tr in tab.select("tr"):
        th, td = tr.select_one("th.bLab"), tr.select_one("td.bDat")
        if not th or not td:
            continue
        et = th.get_text(strip=True).rstrip(":").strip()
        et = EQUIVALENTES.get(et, et)
        val = td.get_text(" ", strip=True)
        if et:
            d[et] = val
        elif val:
            d["Property Address"] = (d.get("Property Address", "") + " " + val).strip()
    return d
