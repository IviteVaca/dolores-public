"""Calculos para decidir: montos numericos, relacion valor/oferta, margen,
dias hasta la subasta, vistas rapidas y resumenes. Sin interfaz."""
import re
import statistics
from datetime import datetime, date

from . import clasificar as _clasif

# Columnas calculadas que se agregan a cada propiedad
COL_RATIO = "Valor/Oferta"
COL_MARGEN = "Margen"
COL_DIAS = "Dias"
COL_RIESGO = "Riesgo FEMA"
COL_DECISION = "Decision"
COL_MOTIVO = "Motivo decision"
COL_ESTATUS = "Estatus"
COL_TIPO = "Tipo"
SIRVE, DESCARTADA, REVISAR = "Sirve", "Descartada", "Revisar"

VISTAS = {
    "Todas (por fecha de subasta)": (None, "_fecha", False),
    "Solo activas": (lambda r: r.get("_estatus", "Activa") in ("Activa", ""), "_fecha", False),
    "Redimidas (el dueno pago)": (lambda r: r.get("_estatus") == "Redimida", "_fecha", False),
    "Vendidas": (lambda r: r.get("_estatus") == "Vendida", "_fecha", False),
    "Canceladas / ya no aparecen": (lambda r: r.get("_estatus") in ("Cancelada", "Ya no aparece"),
                                    "_fecha", False),
    "Mejores oportunidades (Assessed / Oferta)": (lambda r: r["_ratio"] is not None, "_ratio", True),
    "Mayor margen (Assessed - Oferta)": (lambda r: r["_margen"] is not None, "_margen", True),
    "Assessed mayor que la oferta": (lambda r: (r["_ratio"] or 0) > 1, "_ratio", True),
    "Mayor Assessed Value": (lambda r: r["_assessed"] is not None, "_assessed", True),
    "Ofertas mas caras": (None, "_bid", True),
    "Ofertas mas baratas": (None, "_bid", False),
    "Proximos 7 dias": (lambda r: r["_dias"] is not None and 0 <= r["_dias"] <= 7, "_fecha", False),
    "Sin Assessed Value": (lambda r: r["_assessed"] is None, "_bid", False),
    "Favoritas": (lambda r: r.get("_fav"), "_fecha", False),
    "Esconder las que ya revise": (lambda r: not r.get("_visto"), "_fecha", False),
    "Solo las que ya revise": (lambda r: bool(r.get("_visto")), "_fecha", False),
    "FEMA: sirven": (lambda r: r.get("_decision") == SIRVE, "_ratio", True),
    "FEMA: a revisar": (lambda r: r.get("_decision") == REVISAR, "_ratio", True),
    "FEMA: descartadas": (lambda r: r.get("_decision") == DESCARTADA, "_ratio", True),
    "FEMA: riesgo bajo": (lambda r: r.get("_fema", {}).get("riesgo") == "Bajo", "_ratio", True),
    "FEMA: riesgo moderado": (lambda r: r.get("_fema", {}).get("riesgo") == "Moderado",
                              "_ratio", True),
    "FEMA: riesgo alto": (lambda r: r.get("_fema", {}).get("riesgo") == "Alto", "_ratio", True),
    "FEMA: imposible construir": (lambda r: r.get("_fema", {}).get("riesgo") ==
                                  "Imposible construir", "_bid", False),
    "FEMA: sin analizar": (lambda r: not r.get("_fema"), "_fecha", False),
    "Tipo: Lotes residenciales": (lambda r: r.get("_tipo") == "Lote residencial", "_ratio", True),
    "Tipo: Condominios": (lambda r: r.get("_tipo") == "Condominio", "_ratio", True),
    "Tipo: Terrenos": (lambda r: r.get("_tipo") == "Terreno", "_ratio", True),
    "Tipo: Casas moviles": (lambda r: r.get("_tipo") in ("Casa movil", "Casa manufacturada"),
                            "_ratio", True),
    "Tipo: Comercial/Industrial": (lambda r: r.get("_tipo") in ("Comercial", "Industrial",
                                   "Bodega", "Oficina"), "_ratio", True),
    "Tipo: Villas/Townhomes": (lambda r: r.get("_tipo") in ("Villa", "Townhome", "Townhouse"),
                               "_ratio", True),
    "Tipo: Multi-lote": (lambda r: r.get("_clasif", {}).get("multi_lote"), "_ratio", True),
    "Tipo: Multi-dueno": (lambda r: r.get("_clasif", {}).get("multi_dueno"), "_ratio", True),
}


def dinero(txt):
    """'$63,572.00' -> 63572.0 ; '' -> None"""
    if txt in (None, ""):
        return None
    if isinstance(txt, (int, float)):
        return float(txt)
    limpio = re.sub(r"[^\d.\-]", "", str(txt))
    try:
        return float(limpio) if limpio else None
    except ValueError:
        return None


def fmt_dinero(v):
    return "" if v is None else f"${v:,.0f}"


def fecha_subasta(r):
    hora = str(r.get("Hora Subasta", ""))[:10]
    for txt, fmt in ((hora, "%m/%d/%Y"), (str(r.get("Fecha Subasta", "")), "%A %B %d, %Y")):
        try:
            return datetime.strptime(txt.strip(), fmt).date()
        except ValueError:
            continue
    return None


def clave(r):
    """Identifica una propiedad entre busquedas (para favoritas)."""
    return f'{r.get("Condado", "")}|{r.get("AID", "")}'


def enriquecer(r, hoy=None):
    """Agrega campos numericos (_bid, _assessed, _ratio, _margen, _fecha, _dias)
    y las columnas visibles calculadas. Modifica y devuelve la misma fila."""
    hoy = hoy or date.today()
    bid = dinero(r.get("Opening Bid"))
    ass = dinero(r.get("Assessed Value"))
    f = fecha_subasta(r)
    r["_bid"] = bid
    r["_assessed"] = ass
    r["_ratio"] = (ass / bid) if (bid and ass is not None) else None
    r["_margen"] = (ass - bid) if (bid is not None and ass is not None) else None
    r["_fecha"] = f
    r["_dias"] = (f - hoy).days if f else None
    r[COL_RATIO] = f'{r["_ratio"]:.1f}x' if r["_ratio"] is not None else ""
    r[COL_MARGEN] = fmt_dinero(r["_margen"])
    r[COL_DIAS] = "" if r["_dias"] is None else str(r["_dias"])
    r.setdefault("_fav", False)
    r[COL_ESTATUS] = r.get("_estatus") or ""
    info = _clasif.enriquecer(r)
    r[COL_TIPO] = info.get("tipo", "")
    enriquecer_fema(r)
    return r


def descuento(r):
    """% que la oferta esta por debajo del Assessed: (Assessed - Oferta) / Assessed."""
    if not r.get("_assessed") or r.get("_bid") is None:
        return None
    return 100 * (r["_assessed"] - r["_bid"]) / r["_assessed"]


def decidir(r, margen_min=None):
    """Regla de decision con FEMA:
      imposible construir      -> Descartada
      riesgo alto o moderado   -> Sirve solo si el descuento >= margen_min
      riesgo bajo              -> Sirve
      sin zona / sin Assessed  -> Revisar (a mano)
    Devuelve (decision, motivo)."""
    from . import config
    margen_min = config.MARGEN_MIN_RIESGO if margen_min is None else margen_min
    f = r.get("_fema")
    if not f:
        return "", ""
    riesgo = f.get("riesgo")
    if riesgo == "Imposible construir":
        return DESCARTADA, "zona donde no se puede construir (floodway)"
    if riesgo == "Bajo":
        return SIRVE, "zona de riesgo minimo"
    if riesgo in ("Alto", "Moderado"):
        d = descuento(r)
        if d is None:
            return REVISAR, f"riesgo {riesgo.lower()} y sin Assessed Value para comparar"
        if d >= margen_min:
            return SIRVE, f"riesgo {riesgo.lower()}, pero la oferta esta {d:.0f}% bajo el Assessed"
        return DESCARTADA, (f"riesgo {riesgo.lower()} y la oferta solo esta {d:.0f}% bajo el "
                            f"Assessed (minimo {margen_min:g}%)")
    return REVISAR, f.get("ubicacion") or "sin zona FEMA"


def enriquecer_fema(r, margen_min=None):
    f = r.get("_fema") or {}
    r["_decision"], r["_motivo"] = decidir(r, margen_min)
    zona = f.get("zona", "")
    r[COL_RIESGO] = (f.get("riesgo", "") + (f" ({zona})" if zona else "")) if f else ""
    r[COL_DECISION] = r["_decision"]
    r[COL_MOTIVO] = r["_motivo"]
    return r


def valor_orden(r, col):
    """Valor para ordenar una columna visible (numerico cuando corresponde)."""
    num = {"Opening Bid": "_bid", "Assessed Value": "_assessed", COL_RATIO: "_ratio",
           COL_MARGEN: "_margen", COL_DIAS: "_dias", "Fecha Subasta": "_fecha", "Fav": "_fav"}
    if col in num:
        v = r.get(num[col])
        return (v is None, v if v is not None else 0)
    return (False, str(r.get(col, "")).lower())


def filtrar(filas, c):
    """c: dict con texto, estado, condado, bid_min, bid_max, ass_min, ratio_min,
    fecha_desde, fecha_hasta, vista. Devuelve la lista filtrada y ordenada."""
    texto = (c.get("texto") or "").strip().lower()
    pred, key, desc = VISTAS.get(c.get("vista"), (None, "_fecha", False))
    out = []
    for r in filas:
        if c.get("estado") and r.get("Estado") != c["estado"]:
            continue
        if c.get("condado") and r.get("Condado") != c["condado"]:
            continue
        if c.get("bid_min") is not None and (r["_bid"] is None or r["_bid"] < c["bid_min"]):
            continue
        if c.get("bid_max") is not None and (r["_bid"] is None or r["_bid"] > c["bid_max"]):
            continue
        if c.get("ass_min") is not None and (r["_assessed"] is None or r["_assessed"] < c["ass_min"]):
            continue
        if c.get("ratio_min") is not None and (r["_ratio"] is None or r["_ratio"] < c["ratio_min"]):
            continue
        if c.get("fecha_desde") and (r["_fecha"] is None or r["_fecha"] < c["fecha_desde"]):
            continue
        if c.get("fecha_hasta") and (r["_fecha"] is None or r["_fecha"] > c["fecha_hasta"]):
            continue
        if pred and not pred(r):
            continue
        if texto and not any(texto in str(v).lower()
                             for k, v in r.items() if not k.startswith("_")):
            continue
        out.append(r)
    out.sort(key=lambda r: (r.get(key) is None, r.get(key) or 0), reverse=False)
    if desc:
        con = [r for r in out if r.get(key) is not None]
        sin = [r for r in out if r.get(key) is None]
        out = sorted(con, key=lambda r: r[key], reverse=True) + sin
    return out


def totales(filas):
    """KPIs de un conjunto de propiedades."""
    bids = [r["_bid"] for r in filas if r["_bid"] is not None]
    con_ass = [r for r in filas if r["_assessed"] is not None]
    mayor = [r for r in con_ass if (r["_ratio"] or 0) > 1]
    fechas = [r["_fecha"] for r in filas if r["_fecha"] and r["_fecha"] >= date.today()]
    ratios = [r["_ratio"] for r in filas if r["_ratio"] is not None]
    return {
        "propiedades": len(filas),
        "condados": len({r.get("Condado") for r in filas}),
        "oferta_total": sum(bids),
        "oferta_prom": statistics.mean(bids) if bids else None,
        "oferta_mediana": statistics.median(bids) if bids else None,
        "oferta_min": min(bids) if bids else None,
        "oferta_max": max(bids) if bids else None,
        "con_assessed": len(con_ass),
        "assessed_mayor": len(mayor),
        "ratio_mediana": statistics.median(ratios) if ratios else None,
        "proxima": min(fechas) if fechas else None,
    }


def por_condado(filas, resumenes):
    """Una fila por condado revisado, con sus numeros."""
    grupos = {}
    for r in filas:
        grupos.setdefault((r.get("Estado"), r.get("Condado")), []).append(r)
    out, vistos = [], set()
    for res in resumenes:
        k = (res.get("Estado"), res.get("Condado"))
        vistos.add(k)
        out.append(_fila_condado(k, grupos.get(k, []), res.get("Estatus", "")))
    for k, g in grupos.items():            # por si hay filas sin resumen (busqueda abierta de Excel)
        if k not in vistos:
            out.append(_fila_condado(k, g, "ok"))
    return out


def _fila_condado(k, g, estatus):
    t = totales(g)
    ratios = [r["_ratio"] for r in g if r["_ratio"] is not None]
    fechas = sorted({r["_fecha"] for r in g if r["_fecha"]})
    return {
        "Estado": k[0], "Condado": k[1], "Estatus": estatus,
        "Props": t["propiedades"],
        "Oferta prom": t["oferta_prom"], "Oferta min": t["oferta_min"],
        "Mejor V/O": max(ratios) if ratios else None,
        "Assessed > Oferta": t["assessed_mayor"],
        "Dias de subasta": len(fechas),
        "Proxima": fechas[0] if fechas else None,
    }


def nombre_corto(condado):
    """'Hillsborough Taxdeed' -> 'Hillsborough' ; 'Orange Sheriffsaleauctions' -> 'Orange'."""
    return re.sub(r"\s+(tax\s*deed|treasurer'?s?\s*deed.*|sheriff\s*sale\s*auctions?|"
                  r"real\s*foreclose)$", "", str(condado or ""), flags=re.I).strip()


def por_dia(filas):
    """{fecha: [subastas de ese dia (una por condado)]} a partir de por_fecha."""
    dias = {}
    for a in por_fecha(filas):
        if a["_fecha"]:
            dias.setdefault(a["_fecha"], []).append(a)
    for lista in dias.values():
        lista.sort(key=lambda a: -a["Props"])
    return dias


def por_fecha(filas):
    """Agenda: una fila por dia y condado."""
    grupos = {}
    for r in filas:
        grupos.setdefault((r["_fecha"], r.get("Estado"), r.get("Condado")), []).append(r)
    out = []
    for (f, est, cond), g in grupos.items():
        bids = [r["_bid"] for r in g if r["_bid"] is not None]
        ratios = [r["_ratio"] for r in g if r["_ratio"] is not None]
        out.append({"_fecha": f, "Mejor V/O": max(ratios) if ratios else None,
                    "Assessed > Oferta": sum(1 for r in g if (r["_ratio"] or 0) > 1), "Fecha": f.strftime("%a %m/%d/%Y") if f else "",
                    "Dias": "" if f is None else (f - date.today()).days,
                    "Estado": est, "Condado": cond, "Props": len(g),
                    "Oferta total": sum(bids),
                    "Hora": str(g[0].get("Hora Subasta", ""))[11:]})
    out.sort(key=lambda x: (x["_fecha"] is None, x["_fecha"] or date.max, x["Condado"] or ""))
    return out
