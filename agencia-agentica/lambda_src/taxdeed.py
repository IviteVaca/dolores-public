"""Carga lo que produce el scraper (archivos en s3://<bucket>/taxdeed/datos/) en Postgres y Mongo.

Es idempotente: se puede repetir con cada corrida nueva. Actualiza, nunca borra.
Se invoca solo por IAM: {"accion": "importar_taxdeed"}.
"""
import json
import re
from datetime import datetime

from pymongo import UpdateOne

PREFIJO = "taxdeed/datos/"


def _num(v):
    try:
        return round(float(str(v).replace("$", "").replace(",", "")), 2)
    except (TypeError, ValueError):
        return None


def _fecha(v):
    try:
        return datetime.strptime(str(v)[:10], "%Y-%m-%d").date()
    except ValueError:
        return None


def venta(detalle):
    """'Vendida en $68,200.00 a 3rd Party Bidder (...)' -> (68200.0, '3rd Party Bidder')."""
    m = re.search(r"\$\s?([\d,]+(?:\.\d+)?)(?:\s+a\s+([^(|;]+))?", str(detalle or ""))
    return (_num(m.group(1)), (m.group(2) or "").strip() or None) if m else (None, None)


def importar(s3, bucket, pg, mongo, prefijo=PREFIJO):
    if not re.fullmatch(r"taxdeed/(datos|fuentes/[a-z_]+)/", prefijo):
        raise ValueError("prefijo no valido")

    def leer(nombre):
        try:
            return s3.get_object(Bucket=bucket, Key=prefijo + nombre)["Body"].read().decode("utf-8")
        except s3.exceptions.NoSuchKey:
            if nombre == "propiedades.jsonl":
                raise
            return "[]" if nombre.endswith(".json") else ""

    def lineas(nombre):
        return [json.loads(x) for x in leer(nombre).splitlines() if x.strip()]

    props = lineas("propiedades.jsonl")
    filas, detalle = [], []
    for r in props:
        d = r.get("datos") or {}
        precio, comprador = venta(r.get("estatus_detalle")) if r.get("estatus") == "Vendida" else (None, None)
        filas.append((r["condado"], str(r["aid"]), r.get("estado"), r.get("parcel_id") or None, r.get("case_number") or None, d.get("Property Address") or None,
                      _fecha(r.get("fecha_subasta")), _num(r.get("opening_bid")), _num(r.get("assessed")), r.get("estatus") or "Activa", precio, comprador,
                      r.get("primera_vez") or None, r.get("ultima_vez") or None, r.get("ultima_revision") or None))
        detalle.append(UpdateOne({"condado": r["condado"], "aid": str(r["aid"])},
                                 {"$set": {"ficha": d, "dominio": r.get("dominio"), "estatus_detalle": r.get("estatus_detalle")}}, upsert=True))
    historial = [(h["condado"], str(h["aid"]), h["cuando"], h["campo"], h.get("antes"), h.get("despues")) for h in lineas("historial.jsonl")]
    barridos = [(b["cuando"], b.get("tipo"), b.get("estado"), b["condado"], _fecha(b.get("desde")), _fecha(b.get("hasta")), b.get("estatus"),
                 b.get("nuevas"), b.get("vistas"), b.get("cambios")) for b in lineas("barridos.jsonl")]

    con = pg()
    with con.cursor() as c:  # para contar nuevas y anotar cambios de estado
        c.execute("select condado, aid, estatus from td_propiedades")
        antes = {(a, b): e for a, b, e in c.fetchall()}
    ahora = datetime.now().astimezone()
    nuevas = sum(1 for f in filas if (f[0], f[1]) not in antes)
    cambiadas = [(f[0], f[1], ahora, "estatus", antes[(f[0], f[1])], f[9]) for f in filas if (f[0], f[1]) in antes and antes[(f[0], f[1])] != f[9]]
    with con.transaction(), con.cursor() as c:
        if cambiadas:
            c.executemany("insert into td_historial (condado, aid, cuando, campo, antes, despues) values (%s,%s,%s,%s,%s,%s) on conflict do nothing", cambiadas)
        c.executemany(
            "insert into td_propiedades (condado, aid, estado_us, parcel_id, case_number, direccion, fecha_subasta, opening_bid, assessed, estatus, "
            "precio_venta, comprador_tipo, primera_vez, ultima_vez, ultima_revision) values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) "
            "on conflict (condado, aid) do update set estatus = excluded.estatus, opening_bid = excluded.opening_bid, assessed = excluded.assessed, "
            "fecha_subasta = excluded.fecha_subasta, direccion = coalesce(excluded.direccion, td_propiedades.direccion), "
            "precio_venta = coalesce(excluded.precio_venta, td_propiedades.precio_venta), comprador_tipo = coalesce(excluded.comprador_tipo, td_propiedades.comprador_tipo), "
            "ultima_vez = excluded.ultima_vez, ultima_revision = excluded.ultima_revision", filas)
        c.executemany("insert into td_historial (condado, aid, cuando, campo, antes, despues) values (%s,%s,%s,%s,%s,%s) on conflict do nothing", historial)
        c.executemany("insert into td_barridos (cuando, tipo, estado_us, condado, desde, hasta, estatus, nuevas, vistas, cambios) "
                      "values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) on conflict do nothing", barridos)

    geo = []
    try:
        for g in lineas("geo.jsonl"):
            datos = {k: g[k] for k in ("riesgo", "zona_fema", "exacta") if k in g}
            if "lat" in g:
                datos["geo"] = {"type": "Point", "coordinates": [g["lon"], g["lat"]]}
            geo.append(UpdateOne({"condado": g["condado"], "aid": g["aid"]}, {"$set": datos}, upsert=True))
    except s3.exceptions.NoSuchKey:
        pass

    db = mongo()
    db.td_detalle.create_index([("condado", 1), ("aid", 1)], unique=True)
    for i in range(0, len(detalle), 500):
        db.td_detalle.bulk_write(detalle[i:i + 500], ordered=False)

    for i in range(0, len(geo), 500):
        db.td_detalle.bulk_write(geo[i:i + 500], ordered=False)
    db.td_detalle.create_index([("geo", "2dsphere")])

    fotos = [o["Key"] for o in s3.list_objects_v2(Bucket=bucket, Prefix="taxdeed/sampling-fotos/").get("Contents", [])]
    sampling = json.loads(leer("sampling.json"))
    for s in sampling:
        doc = {k: v for k, v in s.items() if k not in ("id", "imagen1", "imagen2", "imagen3")}
        doc["fotos"] = [f for f in fotos if f.rsplit("/", 1)[-1].startswith(f"{s['id']}-")]
        # lo que ya se haya editado a mano en la nube no se pisa al volver a importar
        db.td_sampling.update_one({"origen_id": s["id"]}, {"$setOnInsert": {"origen_id": s["id"], **doc}}, upsert=True)

    with con.cursor() as c:
        c.execute("select estatus, count(*), count(precio_venta) from td_propiedades group by 1 order by 2 desc")
        estados = [{"estatus": e, "propiedades": n, "con_precio_venta": p} for e, n, p in c.fetchall()]
    return {"nuevas": nuevas, "cambios": len(cambiadas), "postgres": estados, "historial": len(historial), "barridos": len(barridos), "mongo_detalle": db.td_detalle.estimated_document_count(),
            "mongo_sampling": db.td_sampling.estimated_document_count()}


# ------------------------------ consulta desde el chat ------------------------------
pg = mongo = filas = None  # los entrega asistente.py

ORDEN = {"oportunidad": "(p.assessed / nullif(p.opening_bid, 0)) desc nulls last", "precio": "p.opening_bid asc nulls last",
         "fecha": "p.fecha_subasta asc nulls last", "precio_venta": "p.precio_venta desc nulls last"}
COLUMNAS = ("p.id, p.condado, p.aid, p.estado_us, p.parcel_id, p.direccion, p.fecha_subasta, p.opening_bid, p.assessed, p.estatus, p.precio_venta, "
            "coalesce(g.favorita, false) as favorita, coalesce(g.gusta, false) as gusta, coalesce(g.descartada, false) as descartada, g.nota")


def _tarjetas(rs):
    """Junta lo de Postgres con lo de Mongo (coordenadas, riesgo, enlace del condado)."""
    if not rs:
        return []
    det = {(d["condado"], d["aid"]): d for d in mongo().td_detalle.find({"$or": [{"condado": r["condado"], "aid": r["aid"]} for r in rs]}, {"_id": 0})}
    salida = []
    for r in rs:
        d = det.get((r["condado"], r["aid"]), {})
        ficha = d.get("ficha") or {}
        geo = (d.get("geo") or {}).get("coordinates")
        ratio = float(r["assessed"]) / float(r["opening_bid"]) if r["assessed"] and r["opening_bid"] else None
        salida.append({"id": r["id"], "condado": r["condado"], "estado_us": r["estado_us"], "direccion": r["direccion"] or "Sin dirección",
                       "parcel_id": r["parcel_id"], "fecha_subasta": str(r["fecha_subasta"]) if r["fecha_subasta"] else None,
                       "oferta": float(r["opening_bid"]) if r["opening_bid"] is not None else None,
                       "avaluo": float(r["assessed"]) if r["assessed"] is not None else None, "veces": round(ratio, 1) if ratio else None,
                       "estatus": r["estatus"], "precio_venta": float(r["precio_venta"]) if r["precio_venta"] is not None else None,
                       "favorita": r["favorita"], "gusta": r["gusta"], "descartada": r["descartada"], "nota": r["nota"], "riesgo": d.get("riesgo"), "lon": geo[0] if geo else None, "lat": geo[1] if geo else None,
                       "url": ficha.get("URL"), "legal": ficha.get("Legal Description")})
    return salida


def _mostrar(ctx, tarjetas):
    if ctx is not None:
        ya = {t["id"] for t in ctx.setdefault("fichas", [])}
        ctx["fichas"] += [t for t in tarjetas if t["id"] not in ya]
        del ctx["fichas"][12:]
    return [{k: t[k] for k in ("id", "condado", "direccion", "fecha_subasta", "oferta", "avaluo", "veces", "estatus", "precio_venta", "riesgo")} for t in tarjetas]


def tax_buscar(zona=None, estado_us=None, precio_max=None, precio_min=None, estatus=None, riesgo=None, solo_guardadas=False, incluir_pasadas=False,
               orden="oportunidad", limite=6, _ctx=None, **_):
    donde, args = [], [_ctx["usuario"]]
    for palabra in [x for x in str(zona or "").replace(",", " ").split() if x.lower() not in ("county", "condado", "de", "en")]:
        donde.append("(p.condado ilike %s or p.direccion ilike %s)")
        args += [f"%{palabra}%", f"%{palabra}%"]
    if estado_us:
        donde.append("p.estado_us = %s")
        args.append(str(estado_us).upper()[:2])
    if precio_max is not None:
        donde.append("p.opening_bid <= %s")
        args.append(float(precio_max))
    if precio_min is not None:
        donde.append("p.opening_bid >= %s")
        args.append(float(precio_min))
    if solo_guardadas:
        donde.append("g.favorita")
    elif estatus:
        donde.append("p.estatus = %s")
        args.append(estatus)
    elif not incluir_pasadas:  # lo normal: lo que todavia se puede comprar
        donde.append("p.estatus = 'Activa' and p.fecha_subasta >= current_date")
    if riesgo:
        d = list(mongo().td_detalle.find({"riesgo": riesgo}, {"condado": 1, "aid": 1, "_id": 0}))
        donde.append("(p.condado || '|' || p.aid) = any(%s)")
        args.append([f"{x['condado']}|{x['aid']}" for x in d])
    base = ("from td_propiedades p left join td_guardadas g on g.propiedad_id = p.id and g.usuario = %s"
            + (" where " + " and ".join(donde) if donde else ""))
    total = filas(f"select count(*) as n {base}", args)[0]["n"]
    n = max(1, min(12, int(limite)))
    rs = filas(f"select {COLUMNAS} {base} order by {ORDEN.get(orden, ORDEN['oportunidad'])}, p.id limit {n}", args)
    al_dia = filas("select max(ultima_vez)::date as d from td_propiedades")[0]["d"]
    return {"total_que_cumplen": total, "propiedades": _mostrar(_ctx, _tarjetas(rs)), "datos_al": str(al_dia),
            "nota": "Las tarjetas con foto se muestran solas debajo de tu respuesta: resume en pocas lineas y cita cada una por su #id; no repitas todos los datos. "
                    "El avaluo es fiscal (del condado), no de mercado, y la oferta inicial no es el precio final."}


def tax_ficha(id, _ctx=None, **_):
    rs = filas(f"select {COLUMNAS} from td_propiedades p left join td_guardadas g on g.propiedad_id = p.id and g.usuario = %s where p.id = %s", (_ctx["usuario"], int(id)))
    if not rs:
        return {"error": "no existe esa propiedad de tax deed"}
    t = _tarjetas(rs)
    hist = filas("select cuando::date as fecha, antes, despues from td_historial where condado = %s and aid = %s order by cuando", (rs[0]["condado"], rs[0]["aid"]))
    _mostrar(_ctx, t)
    return {"propiedad": {k: v for k, v in t[0].items() if k not in ("lon", "lat")}, "historial": [{k: str(v) for k, v in h.items()} for h in hist]}


def guardar(usuario, ids, favorita=True, nota=None):
    hechas = 0
    with pg().cursor() as c:
        for i in ids[:30]:
            c.execute("insert into td_guardadas (propiedad_id, usuario, favorita, nota) select id, %s, %s, %s from td_propiedades where id = %s "
                      "on conflict (propiedad_id, usuario) do update set favorita = excluded.favorita, nota = coalesce(excluded.nota, td_guardadas.nota), actualizada = now()",
                      (usuario, bool(favorita), nota, int(i)))
            hechas += c.rowcount
    return hechas


def tax_guardar(ids, favorita=True, nota=None, _ctx=None, **_):
    n = guardar(_ctx["usuario"], ids if isinstance(ids, list) else [ids], favorita, nota)
    return {"aplicado": bool(n), "propiedades": n, "accion": "guardadas" if favorita else "quitadas de guardadas"}


def tax_metricas(zona=None, **_):
    donde, args = "", []
    if zona:
        donde, args = " where condado ilike %s", [f"%{zona}%"]
    por = filas(f"select * from td_metricas_condado{donde} order by redimidas + vendidas desc limit 12", args)
    tot = filas(f"select count(*) as propiedades, count(*) filter (where estatus='Redimida') as redimidas, count(*) filter (where estatus='Vendida') as vendidas, "
                f"count(*) filter (where estatus='Subasta pasada') as sin_resultado, round(avg(precio_venta), 2) as venta_promedio, "
                f"round(avg(precio_venta / nullif(opening_bid, 0)), 2) as veces_sobre_oferta_inicial from td_propiedades{donde}", args)[0]
    return {"total": tot, "por_condado": por,
            "advertencia": "La muestra de vendidas es muy pequena y la mayoria de subastas pasadas aun no tiene resultado revisado: no saques conclusiones fuertes."}


HERRAMIENTAS = {f.__name__: f for f in (tax_buscar, tax_ficha, tax_guardar, tax_metricas)}
CON_CONTEXTO = {"tax_buscar", "tax_ficha", "tax_guardar"}


def _spec(nombre, descripcion, props=None, requeridos=None):
    return {"toolSpec": {"name": nombre, "description": descripcion, "inputSchema": {"json": {"type": "object", "properties": props or {}, "required": requeridos or []}}}}


_S, _N, _B = {"type": "string"}, {"type": "number"}, {"type": "boolean"}
SPECS = [
    _spec("tax_buscar", "Propiedades de subasta TAX DEED (Florida, Texas y Georgia) del scraper. NO son los lotes propios (esos son buscar_propiedades). Muestra tarjetas con foto y mapa. "
          "zona = ciudad, condado o codigo postal. Por defecto solo las activas con subasta futura.",
          {"zona": _S, "estado_us": {"type": "string", "enum": ["FL", "TX", "GA"]}, "precio_max": _N, "precio_min": _N,
           "estatus": {"type": "string", "enum": ["Activa", "Redimida", "Vendida", "Cancelada", "Subasta pasada", "Sin postor", "Futura"]},
           "riesgo": {"type": "string", "enum": ["Bajo", "Moderado", "Alto", "Imposible construir"]}, "solo_guardadas": _B, "incluir_pasadas": _B,
           "orden": {"type": "string", "enum": ["oportunidad", "precio", "fecha", "precio_venta"]}, "limite": _N}),
    _spec("tax_ficha", "Ficha completa de una propiedad de tax deed por su #id, con historial.", {"id": _N}, ["id"]),
    _spec("tax_guardar", "Guarda (o quita) propiedades de tax deed en las favoritas de la persona.", {"ids": {"type": "array", "items": _N}, "favorita": _B, "nota": _S}, ["ids"]),
    _spec("tax_metricas", "Cuantas se redimen, cuantas se venden y en cuanto, por condado.", {"zona": _S}),
]


# ------------------------------ pagina "Tax Deed" (botones de la persona, sin modelo) ------------------------------
def listar(usuario, f):
    """Propiedades para la pagina, con filtros y paginas."""
    donde, args = [], [usuario]
    vista = f.get("vista")
    for palabra in str(f.get("zona") or "").replace(",", " ").split()[:5]:
        donde.append("(p.condado ilike %s or p.direccion ilike %s)")
        args += [f"%{palabra}%", f"%{palabra}%"]
    if f.get("estado_us") in ("FL", "TX", "GA"):
        donde.append("p.estado_us = %s")
        args.append(f["estado_us"])
    for clave, op in (("desde", ">="), ("hasta", "<=")):
        v = str(f.get(clave) or "").replace(",", "")
        if v.replace(".", "", 1).isdigit():
            donde.append(f"p.opening_bid {op} %s")
            args.append(float(v))
    if vista == "guardadas":
        donde.append("(g.favorita or g.gusta)")
    else:
        donde.append("coalesce(g.descartada, false) = false")
        situacion = f.get("situacion") or "proximas"
        if situacion == "proximas":
            donde.append("p.estatus = 'Activa' and p.fecha_subasta >= current_date")
        elif situacion != "todas":
            donde.append("p.estatus = %s")
            args.append(str(situacion)[:30])
    if f.get("ids"):
        donde.append("p.id = any(%s)")
        args.append([int(i) for i in f["ids"][:50]])
    if f.get("riesgo") in ("Bajo", "Moderado", "Alto"):
        d = mongo().td_detalle.find({"riesgo": f["riesgo"]}, {"condado": 1, "aid": 1, "_id": 0})
        donde.append("(p.condado || '|' || p.aid) = any(%s)")
        args.append([f"{x['condado']}|{x['aid']}" for x in d])
    base = "from td_propiedades p left join td_guardadas g on g.propiedad_id = p.id and g.usuario = %s" + (" where " + " and ".join(donde) if donde else "")
    total = filas(f"select count(*) as n {base}", args)[0]["n"]
    if vista == "mapa":  # todos los puntos, livianos: el navegador los agrupa
        rs = filas(f"select p.id, p.condado, p.aid, p.direccion, p.opening_bid, p.assessed, p.fecha_subasta, coalesce(g.favorita, false) as favorita {base} order by p.id limit 9000", args)
        geo = {(d["condado"], d["aid"]): d for d in mongo().td_detalle.find({"geo": {"$exists": True}}, {"_id": 0, "condado": 1, "aid": 1, "geo": 1, "riesgo": 1})}
        puntos = []
        for r in rs:
            d = geo.get((r["condado"], r["aid"]))
            if d:
                lon, lat = d["geo"]["coordinates"]
                puntos.append({"id": r["id"], "direccion": r["direccion"] or "Sin dirección", "lat": round(lat, 6), "lon": round(lon, 6), "riesgo": d.get("riesgo"),
                               "oferta": float(r["opening_bid"]) if r["opening_bid"] is not None else None, "avaluo": float(r["assessed"]) if r["assessed"] is not None else None,
                               "fecha_subasta": str(r["fecha_subasta"]) if r["fecha_subasta"] else None, "favorita": r["favorita"]})
        al_dia = filas("select max(ultima_vez)::date as d from td_propiedades")[0]["d"]
        return {"total": total, "propiedades": puntos, "datos_al": str(al_dia)}
    tam = max(1, min(600, int(f.get("tam") or 24)))
    salto = max(0, int(f.get("pagina") or 0)) * tam
    orden = {"oportunidad": ORDEN["oportunidad"], "precio": ORDEN["precio"], "fecha": ORDEN["fecha"]}.get(f.get("orden"), ORDEN["oportunidad"])
    rs = filas(f"select {COLUMNAS} {base} order by {orden}, p.id limit {tam} offset {salto}", args)
    tarjetas = _tarjetas(rs)
    al_dia = filas("select max(ultima_vez)::date as d from td_propiedades")[0]["d"]
    return {"total": total, "propiedades": tarjetas, "datos_al": str(al_dia)}


def marcar(usuario, id_, campo, valor, nota=None):
    columna = {"gusta": "gusta", "favorita": "favorita", "descartada": "descartada", "nota": "nota"}.get(campo)
    if not columna:
        raise ValueError("marca no valida")
    v = str(valor or "")[:1500] if columna == "nota" else bool(valor)
    with pg().cursor() as c:
        c.execute(f"insert into td_guardadas (propiedad_id, usuario, {columna}) select id, %s, %s from td_propiedades where id = %s "
                  f"on conflict (propiedad_id, usuario) do update set {columna} = excluded.{columna}, actualizada = now()", (usuario, v, int(id_)))
        return c.rowcount
