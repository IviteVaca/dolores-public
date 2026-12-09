"""Base de datos local (SQLite) con todas las propiedades encontradas.

- propiedades: una fila por subasta (condado + AID), con su estado actual.
- historial:   cada cambio detectado (oferta, estado, fecha...).
- barridos:    cada busqueda / revision que se hizo, para saber que se reviso.

Las busquedas nuevas solo bajan la ficha de lo que no esta aca, y el boton
"Revisar actualizaciones" compara lo guardado contra lo que hoy muestra el sitio.
"""
import json
import sqlite3
import threading
from datetime import datetime, date

from . import config
from .analisis import fecha_subasta, dinero

ACTIVA = "Activa"
REDIMIDA = "Redimida"            # el dueno pago lo que debia
CANCELADA = "Cancelada"
VENDIDA = "Vendida"
NO_APARECE = "Ya no aparece"     # no esta ni en activas ni en cerradas
PASADA = "Subasta pasada"        # la fecha ya paso y no se reviso despues

# campos que si cambian se anotan en el historial
VIGILADOS = ("Opening Bid", "Assessed Value", "Fecha Subasta", "Hora Subasta",
             "Property Address", "Case Number")

_lock = threading.RLock()


def estatus_de_texto(txt):
    """Texto del sitio para una subasta cerrada -> estatus de la base."""
    t = (txt or "").lower()
    if "redeem" in t:
        return REDIMIDA
    if "cancel" in t or "withdraw" in t or "remov" in t or "bankrupt" in t:
        return CANCELADA
    if "sold" in t or "struck" in t or "certificate" in t:
        return VENDIDA
    return CANCELADA if t else NO_APARECE


def _con():
    con = sqlite3.connect(config.DB, timeout=30)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    return con


def iniciar():
    with _lock, _con() as con:
        con.executescript("""
        CREATE TABLE IF NOT EXISTS propiedades (
            condado        TEXT NOT NULL,
            aid            TEXT NOT NULL,
            estado         TEXT,
            dominio        TEXT,
            fecha_subasta  TEXT,          -- YYYY-MM-DD
            case_number    TEXT,
            parcel_id      TEXT,
            opening_bid    REAL,
            assessed       REAL,
            estatus        TEXT DEFAULT 'Activa',
            estatus_detalle TEXT,
            datos          TEXT,          -- todos los campos de la ficha (JSON)
            primera_vez    TEXT,
            ultima_vez     TEXT,          -- ultima vez que se vio en el sitio
            ultima_revision TEXT,
            PRIMARY KEY (condado, aid)
        );
        CREATE INDEX IF NOT EXISTS ix_prop_fecha ON propiedades(fecha_subasta);
        CREATE INDEX IF NOT EXISTS ix_prop_estatus ON propiedades(estatus);
        CREATE TABLE IF NOT EXISTS historial (
            id       INTEGER PRIMARY KEY AUTOINCREMENT,
            condado  TEXT, aid TEXT, cuando TEXT,
            campo    TEXT, antes TEXT, despues TEXT
        );
        CREATE INDEX IF NOT EXISTS ix_hist ON historial(condado, aid);
        CREATE TABLE IF NOT EXISTS vistas (
            condado TEXT NOT NULL, aid TEXT NOT NULL, cuando TEXT, nota TEXT,
            PRIMARY KEY (condado, aid)
        );
        CREATE TABLE IF NOT EXISTS barridos (
            id        INTEGER PRIMARY KEY AUTOINCREMENT,
            cuando    TEXT, tipo TEXT, estado TEXT, condado TEXT,
            desde     TEXT, hasta TEXT, estatus TEXT,
            nuevas    INTEGER, vistas INTEGER, cambios INTEGER
        );
        """)


def _ahora():
    return datetime.now().isoformat(timespec="seconds")


def _iso(fila):
    f = fecha_subasta(fila)
    return f.isoformat() if f else None


def _limpia(fila):
    """Solo los campos del sitio (sin los calculados que empiezan con _)."""
    return {k: v for k, v in fila.items() if not k.startswith("_") and k in config.CAMPOS}


# ---------------------------------------------------------------- escritura
def guardar_filas(filas, dominio=""):
    """Inserta propiedades nuevas o actualiza las existentes (anotando cambios).
    Devuelve (nuevas, cambios)."""
    nuevas = cambios = 0
    ahora = _ahora()
    with _lock, _con() as con:
        for f in filas:
            if not f.get("AID") or not f.get("Condado"):
                continue
            datos = _limpia(f)
            previo = con.execute("SELECT datos, estatus FROM propiedades WHERE condado=? AND aid=?",
                                 (f["Condado"], str(f["AID"]))).fetchone()
            if previo is None:
                nuevas += 1
                con.execute("""INSERT INTO propiedades (condado, aid, estado, dominio, fecha_subasta,
                               case_number, parcel_id, opening_bid, assessed, estatus, datos,
                               primera_vez, ultima_vez, ultima_revision)
                               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                            (f["Condado"], str(f["AID"]), f.get("Estado"), dominio, _iso(f),
                             f.get("Case Number"), f.get("Parcel ID"),
                             dinero(f.get("Opening Bid")), dinero(f.get("Assessed Value")),
                             ACTIVA, json.dumps(datos, ensure_ascii=False), ahora, ahora, ahora))
                continue
            antes = json.loads(previo["datos"] or "{}")
            for campo in VIGILADOS:
                a, d = str(antes.get(campo, "") or ""), str(datos.get(campo, "") or "")
                if d and a != d:
                    cambios += 1
                    con.execute("INSERT INTO historial (condado, aid, cuando, campo, antes, despues) "
                                "VALUES (?,?,?,?,?,?)", (f["Condado"], str(f["AID"]), ahora, campo, a, d))
            antes.update({k: v for k, v in datos.items() if v not in (None, "")})
            if previo["estatus"] != ACTIVA:
                cambios += 1
                con.execute("INSERT INTO historial (condado, aid, cuando, campo, antes, despues) "
                            "VALUES (?,?,?,?,?,?)",
                            (f["Condado"], str(f["AID"]), ahora, "estatus", previo["estatus"], ACTIVA))
            con.execute("""UPDATE propiedades SET estado=?, fecha_subasta=?, case_number=?, parcel_id=?,
                           opening_bid=?, assessed=?, estatus=?, estatus_detalle=NULL, datos=?,
                           ultima_vez=?, ultima_revision=?, dominio=COALESCE(NULLIF(?, ''), dominio)
                           WHERE condado=? AND aid=?""",
                        (f.get("Estado"), _iso(antes), antes.get("Case Number"), antes.get("Parcel ID"),
                         dinero(antes.get("Opening Bid")), dinero(antes.get("Assessed Value")), ACTIVA,
                         json.dumps(antes, ensure_ascii=False), ahora, ahora, dominio,
                         f["Condado"], str(f["AID"])))
    return nuevas, cambios


def marcar_vistas(estado, condado, vistos):
    """vistos: {aid: {"Fecha Subasta":..., "Hora Subasta":...}} de propiedades que siguen
    activas. Las vuelve a Activa si hacia falta y anota si les cambiaron la fecha."""
    conocidos = aids_conocidos(condado)          # sin ficha no se inserta nada
    filas = [{"Estado": estado, "Condado": condado, "AID": aid, **meta}
             for aid, meta in vistos.items() if str(aid) in conocidos]
    return guardar_filas(filas)


def cambiar_estatus(condado, aid, estatus, detalle=""):
    """Devuelve True si el estatus cambio (y lo anota en el historial)."""
    ahora = _ahora()
    with _lock, _con() as con:
        previo = con.execute("SELECT estatus, estatus_detalle FROM propiedades WHERE condado=? AND aid=?",
                             (condado, str(aid))).fetchone()
        if previo is None:
            return False
        cambio = previo["estatus"] != estatus or (previo["estatus_detalle"] or "") != (detalle or "")
        if cambio:
            con.execute("INSERT INTO historial (condado, aid, cuando, campo, antes, despues) "
                        "VALUES (?,?,?,?,?,?)",
                        (condado, str(aid), ahora, "estatus",
                         f'{previo["estatus"]} {previo["estatus_detalle"] or ""}'.strip(),
                         f"{estatus} {detalle or ''}".strip()))
        con.execute("UPDATE propiedades SET estatus=?, estatus_detalle=?, ultima_revision=? "
                    "WHERE condado=? AND aid=?", (estatus, detalle, ahora, condado, str(aid)))
        return cambio


def registrar_barrido(tipo, estado, condado, desde, hasta, estatus, nuevas=0, vistas=0, cambios=0):
    with _lock, _con() as con:
        con.execute("""INSERT INTO barridos (cuando, tipo, estado, condado, desde, hasta, estatus,
                       nuevas, vistas, cambios) VALUES (?,?,?,?,?,?,?,?,?,?)""",
                    (_ahora(), tipo, estado, condado,
                     desde.isoformat() if isinstance(desde, date) else desde,
                     hasta.isoformat() if isinstance(hasta, date) else hasta,
                     estatus, nuevas, vistas, cambios))


# ---------------------------------------------------------------- ya revisadas
def marcar_visto(condado, aid, visto=True, nota=""):
    """Marca (o desmarca) una propiedad como 'ya la revise', para no volver a
    perder tiempo mirandola. Queda guardado en la base, no en la pantalla."""
    with _lock, _con() as con:
        if visto:
            con.execute("INSERT OR REPLACE INTO vistas VALUES (?,?,?,?)",
                        (condado, str(aid), _ahora(), nota))
        else:
            con.execute("DELETE FROM vistas WHERE condado=? AND aid=?", (condado, str(aid)))


def vistos():
    """{'condado|aid'} de todo lo ya revisado."""
    with _lock, _con() as con:
        return {f'{r["condado"]}|{r["aid"]}' for r in con.execute("SELECT condado, aid FROM vistas")}


def pegar_vistos(filas):
    """Deja fila['_visto'] = True/False segun lo guardado."""
    marcados = vistos()
    for f in filas:
        f["_visto"] = f'{f.get("Condado")}|{f.get("AID")}' in marcados
    return filas


def marcar_pasadas():
    """Las activas cuya fecha ya paso quedan como 'Subasta pasada'."""
    hoy = date.today().isoformat()
    with _lock, _con() as con:
        return con.execute("UPDATE propiedades SET estatus=? WHERE estatus=? AND fecha_subasta < ?",
                           (PASADA, ACTIVA, hoy)).rowcount


# ---------------------------------------------------------------- lectura
def aids_conocidos(condado):
    with _lock, _con() as con:
        return {r["aid"] for r in con.execute("SELECT aid FROM propiedades WHERE condado=?",
                                              (condado,))}


def cargar(estatus=None, desde=None, condados=None):
    """Propiedades guardadas como filas (mismo formato que devuelve el scraper)."""
    sql, args = "SELECT * FROM propiedades WHERE 1=1", []
    if estatus:
        sql += f" AND estatus IN ({','.join('?' * len(estatus))})"
        args += list(estatus)
    if desde:
        sql += " AND (fecha_subasta >= ? OR fecha_subasta IS NULL)"
        args.append(desde.isoformat() if isinstance(desde, date) else desde)
    if condados:
        sql += f" AND condado IN ({','.join('?' * len(condados))})"
        args += list(condados)
    with _lock, _con() as con:
        filas = [_fila(r) for r in con.execute(sql + " ORDER BY fecha_subasta, condado", args)]
    return pegar_vistos(filas)


def aids_por_fecha(condado, fecha_iso):
    """{aid: estatus} de lo guardado para un condado y dia."""
    with _lock, _con() as con:
        return {r["aid"]: r["estatus"] for r in con.execute(
            "SELECT aid, estatus FROM propiedades WHERE condado=? AND fecha_subasta=?",
            (condado, fecha_iso))}


def cargar_aids(condado, aids):
    """Filas guardadas de esos AIDs (en tandas, por el limite de SQLite)."""
    aids, out = [str(a) for a in aids], []
    for i in range(0, len(aids), 500):
        tanda = aids[i:i + 500]
        out += _cargar_where("condado=? AND aid IN (%s)" % ",".join("?" * len(tanda)), [condado] + tanda)
    return out


def _cargar_where(where, args):
    with _lock, _con() as con:
        filas = [_fila(r) for r in con.execute(f"SELECT * FROM propiedades WHERE {where}", args)]
    return pegar_vistos(filas)


def _fila(r):
    f = json.loads(r["datos"] or "{}")
    f.update({"Estado": r["estado"], "Condado": r["condado"], "AID": r["aid"],
              "_estatus": r["estatus"], "_estatus_detalle": r["estatus_detalle"] or "",
              "_primera_vez": r["primera_vez"], "_ultima_vez": r["ultima_vez"],
              "_ultima_revision": r["ultima_revision"], "_dominio": r["dominio"] or ""})
    return f


def historial(condado, aid):
    with _lock, _con() as con:
        return [dict(r) for r in con.execute(
            "SELECT cuando, campo, antes, despues FROM historial WHERE condado=? AND aid=? "
            "ORDER BY id", (condado, str(aid)))]


def subastas(desde=None):
    """Una fila por (estado, condado, fecha): para elegir que revisar."""
    sql = """SELECT estado, condado, MAX(dominio) AS dominio, fecha_subasta,
                    COUNT(*) AS total,
                    SUM(estatus = 'Activa') AS activas,
                    MAX(ultima_revision) AS ultima_revision
             FROM propiedades WHERE fecha_subasta IS NOT NULL"""
    args = []
    if desde:
        sql += " AND fecha_subasta >= ?"
        args.append(desde.isoformat() if isinstance(desde, date) else desde)
    sql += " GROUP BY estado, condado, fecha_subasta ORDER BY fecha_subasta, condado"
    with _lock, _con() as con:
        return [dict(r) for r in con.execute(sql, args)]


def resumen():
    with _lock, _con() as con:
        tot = con.execute("SELECT COUNT(*) FROM propiedades").fetchone()[0]
        por = {r[0]: r[1] for r in con.execute(
            "SELECT estatus, COUNT(*) FROM propiedades GROUP BY estatus")}
        ult = con.execute("SELECT MAX(cuando) FROM barridos").fetchone()[0]
    return {"total": tot, "por_estatus": por, "ultimo_barrido": ult}
