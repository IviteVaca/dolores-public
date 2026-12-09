"""Clasificador de propiedades a partir del Legal Description.

Extrae: tipo de propiedad, cantidad de lotes, superficie (acres),
interes fraccional, y si es multi-lote o multi-propietario.
"""
import re

# ------------------------------------------------------------------ tipos
# Orden importa: la primera coincidencia gana
TIPOS = [
    # Condominios / Departamentos
    (r"\bCOND(?:O(?:MINIUM)?)?(?:\b|(?=\s))", "Condominio"),
    (r"\bAPARTMENT\b", "Departamento"),
    (r"\bTOWNHOME\b", "Townhome"),
    (r"\bTOWNHOUSE\b", "Townhouse"),
    (r"\bVILLA\b", "Villa"),
    (r"\bTIMESHARE\b", "Timeshare"),
    (r"\bDUPLEX\b", "Duplex"),
    (r"\bTRIPLEX\b", "Triplex"),
    (r"\bQUADRIPLEX\b|FOURPLEX", "Quadriplex"),

    # Movil / Manufacturada
    (r"\bMOBILE\s*HOME\b", "Casa movil"),
    (r"\bMANUFACTURED\b", "Casa manufacturada"),
    (r"\bMOBILE\b", "Casa movil"),

    # Comercial / Industrial
    (r"\bCOMMERCIAL\b", "Comercial"),
    (r"\bINDUSTRIAL\b", "Industrial"),
    (r"\bWAREHOUSE\b", "Bodega"),
    (r"\bOFFICE\s*(?:PARK|BLDG|BUILDING|CONDO|SUITE)\b", "Oficina"),
    (r"\bCHURCH\b", "Iglesia"),
    (r"\bSHOPPING\b", "Comercial"),
    (r"\bRETAIL\b", "Comercial"),
    (r"\bHOTEL\b|MOTEL\b", "Hotel"),
    (r"\bGAS\s*STATION\b", "Gasolinera"),
    (r"\bPARKING\b", "Estacionamiento"),

    # Terrenos / Lotes (ultima prioridad)
    (r"\bTRACT\b", "Terreno"),
    (r"\bPARCEL\b", "Terreno"),
    (r"\bACRE", "Terreno"),
]

# Metes-and-bounds: descripciones legales que empiezan con BEG AT, COMM AT, etc.
_RE_METES = re.compile(
    r"(?:^|\b)(?:BEG(?:IN)?|COMM(?:ENCE)?)\s+AT\b|"
    r"\bPOINT\s+OF\s+(?:BEG|COMMENCEMENT)\b|"
    r"\b(?:NE|NW|SE|SW)\s*1/4\s+OF\s+(?:NE|NW|SE|SW)\s*1/4\b|"
    r"\bSEC(?:TION)?\s+\d+\s+T\d+[SN]\s+R\d+[EW]\b|"
    r"\b\d+\s+\d+[SN]\s+\d+[EW]\b",
    re.IGNORECASE)

# Si tiene LOT/LOTS/LT/LTS pero nada mas especifico, es "Lote residencial"
_RE_LOT = re.compile(r"\bL(?:OT|T)S?\b", re.IGNORECASE)

# ------------------------------------------------------------------ extraccion
_RE_ACRES = re.compile(
    r"([\d,]+\.?\d*)\s*(?:OF\s+AN\s+)?ACRES?\b", re.IGNORECASE)

_RE_MULTI_LOT = re.compile(
    r"L(?:OT|T)S?\s+(\d+)\s+(?:AND|&|THRU|THROUGH|TO|-)\s+(\d+)", re.IGNORECASE)

_RE_LOT_LIST = re.compile(
    r"L(?:OT|T)S?\s+([\d,\s]+(?:AND|&)\s*\d+)", re.IGNORECASE)

_RE_LOT_NUM = re.compile(
    r"\bL(?:OT|T)\s+(?:NO\.?\s*)?(\d+)\b", re.IGNORECASE)

_RE_BLOCK = re.compile(
    r"\bBL(?:OCK|K)\s+(?:NO\.?\s*)?([\"']?\w+[\"']?)\b", re.IGNORECASE)

_RE_UNIT = re.compile(
    r"\bUNIT\s+(?:NO\.?\s*)?([\"']?\w+[\"']?)\b", re.IGNORECASE)

_RE_BLDG = re.compile(
    r"\bBLDG\s+(\w+)\b|\bBUILDING\s+(\w+)\b", re.IGNORECASE)

_RE_SECTION = re.compile(
    r"\bSECTION\s+(\w+)\b|\bSEC\s+(\d+)\b", re.IGNORECASE)

_RE_UNDIVIDED = re.compile(
    r"([\d.]+)\s*UNDIVIDED\s*INTEREST", re.IGNORECASE)

_RE_PLAT = re.compile(
    r"PLAT\s*BOOK\s+(\w+),?\s*PAGE\s+(\w+)|PB\s+(\w+)\s+PG\s+(\w+)", re.IGNORECASE)

_RE_SUBDIVISION = re.compile(
    r"(?:OF|IN)\s+([\w\s'.-]+?)(?:\s*,\s*(?:A\s+)?(?:SUB(?:DIVISION)?|S/D|AN?\s+ADDITION|REPLAT))",
    re.IGNORECASE)

_RE_DIMENSIONS = re.compile(
    r"(\d+)\s*(?:FT|FEET)\s*(?:BY|X)\s*(\d+)\s*(?:FT|FEET)", re.IGNORECASE)

_RE_FRONTAGE = re.compile(
    r"(?:^|[^.\d])(\d+)\s*(?:FT|FEET)\s+(?:OF|ON|ALONG)\b", re.IGNORECASE)


def clasificar(legal_desc):
    """Analiza el Legal Description y devuelve un dict con toda la info extraida.

    Campos posibles:
        tipo            str   - Condominio, Lote residencial, Terreno, etc.
        lotes           int   - cantidad de lotes (1, 2, 7...)
        lote_nums       list  - numeros de lote ["5", "6"]
        bloque          str   - numero/letra de bloque
        unidad          str   - numero de unidad (condo/subdivision)
        edificio        str   - numero de edificio
        seccion         str   - seccion de la subdivision
        acres           float - superficie en acres
        sqft            int   - superficie en pies cuadrados (si hay dimensiones)
        subdivision     str   - nombre de la subdivision
        plat            str   - referencia del plat (libro/pagina)
        interes         float - fraccion si es undivided interest (0.25 = 25%)
        multi_lote      bool  - True si tiene 2+ lotes
        multi_dueno     bool  - True si es undivided interest (multiples duenos)
        dimensiones     str   - "100x150 ft" si se encontro
    """
    if not legal_desc:
        return {"tipo": "Sin datos"}

    texto = legal_desc.upper().strip()
    info = {}

    # -- Tipo de propiedad
    tipo = None
    for patron, nombre in TIPOS:
        if re.search(patron, texto, re.IGNORECASE):
            tipo = nombre
            break
    if not tipo:
        if _RE_LOT.search(texto):
            tipo = "Lote residencial"
        elif _RE_METES.search(texto):
            tipo = "Terreno"
        else:
            tipo = "Sin clasificar"
    info["tipo"] = tipo

    # -- Acres
    m = _RE_ACRES.search(texto)
    if m:
        try:
            info["acres"] = float(m.group(1).replace(",", ""))
        except ValueError:
            pass

    # -- Cantidad de lotes
    m = _RE_MULTI_LOT.search(texto)
    if m:
        a, b = int(m.group(1)), int(m.group(2))
        if "THRU" in texto[m.start():m.end()+5].upper() or \
           "THROUGH" in texto[m.start():m.end()+10].upper() or \
           "-" in m.group(0):
            info["lotes"] = abs(b - a) + 1
            info["lote_nums"] = [str(i) for i in range(min(a, b), max(a, b) + 1)]
        else:
            info["lotes"] = 2
            info["lote_nums"] = [str(a), str(b)]
    else:
        nums = _RE_LOT_NUM.findall(texto)
        if nums:
            info["lote_nums"] = list(dict.fromkeys(nums))
            info["lotes"] = len(info["lote_nums"])
        else:
            info["lotes"] = 1

    info["multi_lote"] = info.get("lotes", 1) > 1

    # -- Bloque
    m = _RE_BLOCK.search(texto)
    if m:
        info["bloque"] = (m.group(1) or m.group(2)).strip('"\'')

    # -- Unidad
    m = _RE_UNIT.search(texto)
    if m:
        info["unidad"] = m.group(1).strip('"\'')

    # -- Edificio
    m = _RE_BLDG.search(texto)
    if m:
        info["edificio"] = (m.group(1) or m.group(2))

    # -- Seccion
    m = _RE_SECTION.search(texto)
    if m:
        info["seccion"] = (m.group(1) or m.group(2))

    # -- Subdivision
    m = _RE_SUBDIVISION.search(legal_desc)
    if m:
        nombre = m.group(1).strip()
        if len(nombre) > 3 and not nombre.upper().startswith(("THE ", "A ")):
            info["subdivision"] = nombre

    # -- Plat
    m = _RE_PLAT.search(texto)
    if m:
        libro = m.group(1) or m.group(3)
        pag = m.group(2) or m.group(4)
        info["plat"] = f"PB {libro} PG {pag}"

    # -- Undivided interest
    m = _RE_UNDIVIDED.search(texto)
    if m:
        try:
            info["interes"] = float(m.group(1))
            info["multi_dueno"] = True
        except ValueError:
            pass
    if "multi_dueno" not in info:
        info["multi_dueno"] = False

    # -- Dimensiones
    m = _RE_DIMENSIONS.search(texto)
    if m:
        w, h = int(m.group(1)), int(m.group(2))
        info["dimensiones"] = f"{w}x{h} ft"
        info["sqft"] = w * h

    # -- Frontage
    if "dimensiones" not in info:
        m = _RE_FRONTAGE.search(texto)
        if m:
            info["frente"] = f"{m.group(1)} ft"

    return info


def resumen(info):
    """Genera una linea resumen legible del analisis."""
    partes = [info.get("tipo", "?")]
    if info.get("lotes", 1) > 1:
        partes.append(f"{info['lotes']} lotes")
    if info.get("acres"):
        partes.append(f"{info['acres']:.2f} acres")
    if info.get("sqft"):
        partes.append(f"{info['sqft']:,} sqft")
    if info.get("dimensiones"):
        partes.append(info["dimensiones"])
    if info.get("subdivision"):
        partes.append(info["subdivision"])
    if info.get("interes"):
        partes.append(f"{info['interes']*100:.0f}% interes")
    if info.get("multi_dueno"):
        partes.append("multi-dueno")
    return " | ".join(partes)


def enriquecer(fila):
    """Agrega campos _clasif y _tipo a una fila de propiedad (in-place)."""
    ld = fila.get("Legal Description", "")
    info = clasificar(ld)
    fila["_clasif"] = info
    fila["_tipo"] = info.get("tipo", "")
    fila["_clasif_resumen"] = resumen(info)
    return info
