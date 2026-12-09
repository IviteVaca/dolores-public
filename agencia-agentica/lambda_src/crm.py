"""Consola de administracion (CRM) de la agencia.

Dirigida por METADATOS: lee la estructura real de PostgreSQL (columnas, tipos, llaves foraneas, listas de valores
permitidos) y expone listar / obtener / crear / actualizar / borrar de forma generica y segura:
  - solo tablas de la lista que existe en la base (nunca nombres que mande el usuario sin validar),
  - columnas validadas contra la estructura, valores siempre como parametros con su tipo,
  - la bitacora es solo de lectura desde la consola y cada cambio deja su rastro,
  - el borrado esta limitado por permisos de la base (rol_crm), no solo por este codigo.
Tambien administra lo no relacional en Mongo: base de conocimiento (con busqueda vectorial), detalle flexible de propiedades
y catalogo de campos.
"""
import json
import os
import re
import uuid
from datetime import datetime, timezone

import boto3
import psycopg
from bson import ObjectId
from psycopg import sql
from psycopg.types.json import Jsonb
from pymongo import MongoClient

REGION = os.environ["REGION"]
EMBED_MODEL_ID = os.environ["EMBED_MODEL_ID"]
_sm = boto3.client("secretsmanager", region_name=REGION)
_bedrock = boto3.client("bedrock-runtime", region_name=REGION)
_s3 = boto3.client("s3", region_name=REGION, config=boto3.session.Config(signature_version="s3v4", s3={"addressing_style": "virtual"}),
                   endpoint_url=f"https://s3.{REGION}.amazonaws.com")
BUCKET = os.environ.get("ARCHIVOS_BUCKET", "")
_pg = None
_mongo = None
_META = None

NOMBRES = {
    "contactos": "Contactos", "clientes": "Clientes", "propiedades": "Propiedades", "tareas": "Tareas", "aprobaciones": "Aprobaciones", "reuniones": "Reuniones",
    "documentos": "Documentos", "reglas": "Reglas", "interacciones": "Interacciones", "productos": "Productos", "marcas": "Marcas",
    "usuarios": "Usuarios", "etiquetas": "Etiquetas", "contratos": "Contratos", "pagos": "Pagos", "comisiones": "Comisiones",
    "agentes_comerciales": "Agentes comerciales", "aliados": "Aliados", "licencias": "Licencias", "cliente_servicios": "Servicios por cliente",
    "propiedad_internos": "Datos internos de propiedades", "evaluaciones_subasta": "Evaluaciones de subasta", "bitacora": "Bitacora",
}
SOLO_LECTURA = {"bitacora"}
PUEDE_BORRAR = {"clientes", "contactos", "tareas", "interacciones", "etiquetas", "documentos", "cliente_servicios"}
ETIQUETA_FK = ("nombre", "titulo", "referencia", "slug", "descripcion")


def _secreto(arn):
    return json.loads(_sm.get_secret_value(SecretId=arn)["SecretString"])


def pg():
    global _pg
    if _pg is None or _pg.closed or _pg.broken:
        s = _secreto(os.environ["PG_SECRET_ARN"])
        _pg = psycopg.connect(host=s["host"], port=s["port"], dbname=s["dbname"], user=s["username"], password=s["password"],
                              sslmode="require", connect_timeout=8, autocommit=True)
    return _pg


def mongo():
    global _mongo
    if _mongo is None:
        s = _secreto(os.environ["MONGO_SECRET_ARN"])
        _mongo = MongoClient(s["uri"], serverSelectionTimeoutMS=8000)[s["dbname"]]
    return _mongo


def embedding(texto):
    r = _bedrock.invoke_model(modelId=EMBED_MODEL_ID, body=json.dumps({"inputText": texto[:8000], "dimensions": 1024, "normalize": True}))
    return json.loads(r["body"].read())["embedding"]


def filas(consulta, args=()):
    with pg().cursor() as c:
        c.execute(consulta, args)
        cols = [d.name for d in c.description]
        return [dict(zip(cols, r)) for r in c.fetchall()]


def seguro(obj):
    return json.loads(json.dumps(obj, default=str))


class Rechazo(Exception):
    pass


# ============================== metadatos ==============================
def tipo_ui(tipo):
    t = tipo.lower()
    if t.endswith("[]"):
        return "array"
    if t in ("bigint", "integer", "smallint"):
        return "int"
    if t.startswith("numeric") or t in ("double precision", "real"):
        return "num"
    if t == "boolean":
        return "bool"
    if t.startswith("timestamp"):
        return "ts"
    if t == "date":
        return "date"
    if t in ("json", "jsonb"):
        return "json"
    return "text"


def meta():
    global _META
    if _META:
        return _META
    cols = filas("""
        select c.relname as tabla, a.attname as col, format_type(a.atttypid, a.atttypmod) as tipo, a.attnotnull as obligatorio,
               a.atthasdef as con_defecto, a.attidentity <> '' as identidad, a.attgenerated <> '' as generada
        from pg_attribute a join pg_class c on c.oid = a.attrelid join pg_namespace n on n.oid = c.relnamespace
        where n.nspname = 'public' and c.relkind = 'r' and a.attnum > 0 and not a.attisdropped and c.relname <> '_migraciones'
        order by c.relname, a.attnum""")
    pks = {r["tabla"]: r["cols"] for r in filas("""
        select c.relname as tabla, array_agg(a.attname order by a.attnum) as cols from pg_index i
        join pg_class c on c.oid = i.indrelid join pg_attribute a on a.attrelid = c.oid and a.attnum = any(i.indkey)
        where i.indisprimary and c.relnamespace = 'public'::regnamespace group by 1""")}
    fks = {(r["tabla"], r["col"]): r["destino"] for r in filas("""
        select c.conrelid::regclass::text as tabla, a.attname as col, c.confrelid::regclass::text as destino
        from pg_constraint c join pg_attribute a on a.attrelid = c.conrelid and a.attnum = c.conkey[1]
        where c.contype = 'f' and array_length(c.conkey, 1) = 1 and c.connamespace = 'public'::regnamespace""")}
    enums = {}
    for r in filas("select conrelid::regclass::text as tabla, pg_get_constraintdef(oid) as d from pg_constraint where contype = 'c' and connamespace = 'public'::regnamespace"):
        m = re.search(r"\(+(\w+)(?:\)?::text)?\)?\s*=\s*ANY", r["d"])
        vals = re.findall(r"'([^']*)'::", r["d"])
        if m and vals:
            enums[(r["tabla"], m.group(1))] = vals
    tablas = {}
    for r in cols:
        t = tablas.setdefault(r["tabla"], {"nombre": NOMBRES.get(r["tabla"], r["tabla"].replace("_", " ").capitalize()), "pk": pks.get(r["tabla"], []),
                                           "solo_lectura": r["tabla"] in SOLO_LECTURA, "puede_borrar": r["tabla"] in PUEDE_BORRAR, "columnas": []})
        t["columnas"].append({
            "nombre": r["col"], "tipo": r["tipo"], "ui": tipo_ui(r["tipo"]), "obligatorio": r["obligatorio"] and not r["con_defecto"] and not r["identidad"],
            "automatica": r["identidad"] or r["generada"], "fk": fks.get((r["tabla"], r["col"])), "opciones": enums.get((r["tabla"], r["col"])),
        })
    _META = tablas
    return tablas


def tabla_valida(nombre):
    m = meta()
    if nombre not in m:
        raise Rechazo("tabla no disponible")
    return m[nombre]


def col_valida(t, nombre):
    for c in t["columnas"]:
        if c["nombre"] == nombre:
            return c
    raise Rechazo(f"columna no valida: {nombre}")


def valor_sql(c, v):
    """Convierte el valor del formulario al tipo de la columna (vacio -> NULL)."""
    if v is None or (isinstance(v, str) and v.strip() == "" and c["ui"] != "text"):
        return None
    if c["ui"] == "json":
        return Jsonb(json.loads(v) if isinstance(v, str) else v)
    if c["ui"] == "array":
        if isinstance(v, str):
            v = [x.strip() for x in v.split(",") if x.strip()]
        return list(v)
    if c["ui"] == "bool":
        return v if isinstance(v, bool) else str(v).lower() in ("true", "1", "si", "on")
    return v


def marcador(c):
    return sql.SQL("%s::{}").format(sql.SQL(c["tipo"]))  # el tipo sale del catalogo de la base, no del usuario


def etiqueta_col(tabla):
    nombres = {c["nombre"] for c in meta()[tabla]["columnas"]}
    return next((e for e in ETIQUETA_FK if e in nombres), None)


def bitacora(usuario, accion, tabla, id_, detalle):
    try:
        with pg().cursor() as c:
            c.execute("insert into bitacora (actor, accion, entidad, entidad_id, detalle) values (%s, %s, %s, %s, %s::jsonb)",
                      (f"usuario:{usuario}", accion, tabla, str(id_), json.dumps(seguro(detalle))[:4000]))
    except Exception as e:
        print("bitacora fallo:", e)


# ============================== acciones SQL genericas ==============================
def listar(p):
    t = tabla_valida(p["tabla"])
    pag, tam = max(1, int(p.get("pagina", 1))), max(1, min(100, int(p.get("tam", 25))))
    cond, args = [], []
    for col, val in (p.get("filtros") or {}).items():
        if val in (None, ""):
            continue
        c = col_valida(t, col)
        cond.append(sql.SQL("{}::text = %s").format(sql.Identifier(col))); args.append(str(val))
    q = (p.get("q") or "").strip()
    if q:
        textos = [c["nombre"] for c in t["columnas"] if c["ui"] == "text"][:8]
        partes = [sql.SQL("{}::text ilike %s").format(sql.Identifier(n)) for n in textos] + [sql.SQL("{}::text = %s").format(sql.Identifier(t["pk"][0]))] * bool(t["pk"])
        cond.append(sql.SQL("(") + sql.SQL(" or ").join(partes) + sql.SQL(")"))
        args += [f"%{q}%"] * len(textos) + ([q] if t["pk"] else [])
    if any(c["nombre"] == "eliminada_en" for c in t["columnas"]):
        cond.append(sql.SQL("eliminada_en is null"))
    donde = sql.SQL(" where ") + sql.SQL(" and ").join(cond) if cond else sql.SQL("")
    orden_col = p.get("orden") if p.get("orden") else (t["pk"][0] if t["pk"] else t["columnas"][0]["nombre"])
    col_valida(t, orden_col)
    direccion = sql.SQL("asc") if p.get("dir") == "asc" else sql.SQL("desc")
    total = filas(sql.SQL("select count(*) as n from {}{}").format(sql.Identifier(p["tabla"]), donde), args)[0]["n"]
    filas_ = filas(sql.SQL("select * from {}{} order by {} {} limit %s offset %s").format(sql.Identifier(p["tabla"]), donde, sql.Identifier(orden_col), direccion),
                   args + [tam, (pag - 1) * tam])
    return {"filas": seguro(filas_), "total": total, "pagina": pag, "tam": tam, "etiquetas_fk": etiquetas_fk(t, filas_)}


def etiquetas_fk(t, filas_):
    salida = {}
    for c in t["columnas"]:
        if not c["fk"]:
            continue
        ids = list({r[c["nombre"]] for r in filas_ if r.get(c["nombre"]) is not None})
        et = etiqueta_col(c["fk"])
        if not ids or not et:
            continue
        pk = meta()[c["fk"]]["pk"]
        if len(pk) != 1:
            continue
        rs = filas(sql.SQL("select {} as id, {} as et from {} where {} = any(%s)").format(
            sql.Identifier(pk[0]), sql.Identifier(et), sql.Identifier(c["fk"]), sql.Identifier(pk[0])), (ids,))
        salida[c["nombre"]] = {str(r["id"]): str(r["et"]) for r in rs}
    return salida


def opciones(p):
    t = tabla_valida(p["tabla"])
    et = etiqueta_col(p["tabla"]) or (t["pk"][0] if t["pk"] else None)
    if not et or len(t["pk"]) != 1:
        return {"opciones": []}
    rs = filas(sql.SQL("select {} as id, {}::text as et from {} order by 2 limit 500").format(sql.Identifier(t["pk"][0]), sql.Identifier(et), sql.Identifier(p["tabla"])))
    return {"opciones": seguro(rs)}


def obtener(p):
    t = tabla_valida(p["tabla"])
    if len(t["pk"]) != 1:
        raise Rechazo("esta tabla no tiene llave simple")
    r = filas(sql.SQL("select * from {} where {} = %s").format(sql.Identifier(p["tabla"]), sql.Identifier(t["pk"][0])), (p["id"],))
    if not r:
        raise Rechazo("no existe")
    return {"fila": seguro(r[0]), "etiquetas_fk": etiquetas_fk(t, r)}


def relacionados(p):
    """Todas las tablas que apuntan a este registro (ficha 360 generica)."""
    tabla = p["tabla"]
    tabla_valida(tabla)
    salida = {}
    for otra, t in meta().items():
        for c in t["columnas"]:
            if c["fk"] == tabla:
                ob = t["pk"][0] if t["pk"] else c["nombre"]
                rs = filas(sql.SQL("select * from {} where {} = %s order by {} desc limit 30").format(sql.Identifier(otra), sql.Identifier(c["nombre"]), sql.Identifier(ob)), (p["id"],))
                if rs:
                    salida[f"{otra}.{c['nombre']}"] = {"tabla": otra, "nombre": t["nombre"], "filas": seguro(rs), "etiquetas_fk": etiquetas_fk(t, rs)}
    return {"relacionados": salida}


def columnas_escribibles(t, valores):
    campos, marcas, args = [], [], []
    for col, v in valores.items():
        c = col_valida(t, col)
        if c["automatica"]:
            continue
        campos.append(sql.Identifier(col)); marcas.append(marcador(c)); args.append(valor_sql(c, v))
    return campos, marcas, args


def crear(p, usuario):
    t = tabla_valida(p["tabla"])
    if t["solo_lectura"]:
        raise Rechazo("tabla de solo lectura")
    if p["tabla"] in ("clientes", "contactos"):  # la misma persona no se crea dos veces
        v = p.get("valores") or {}
        correo_, digitos = (v.get("email") or "").strip(), re.sub(r"\D", "", v.get("telefono") or "")
        previo = filas(sql.SQL("select nombre from {} where (%s <> '' and lower(email) = lower(%s)) or (%s <> '' and regexp_replace(coalesce(telefono, ''), '\\D', '', 'g') = %s) limit 1").format(sql.Identifier(p["tabla"])),
                       (correo_, correo_, digitos, digitos))
        if previo:
            raise Rechazo(f"Ya existe: {previo[0]['nombre']} tiene ese correo o teléfono. Edítalo en lugar de crear otro.")
    campos, marcas, args = columnas_escribibles(t, {k: v for k, v in (p.get("valores") or {}).items() if v not in ("", None)})
    if campos:
        q = sql.SQL("insert into {} ({}) values ({}) returning *").format(sql.Identifier(p["tabla"]), sql.SQL(", ").join(campos), sql.SQL(", ").join(marcas))
    else:
        q = sql.SQL("insert into {} default values returning *").format(sql.Identifier(p["tabla"]))
    fila = filas(q, args)[0]
    bitacora(usuario, "crear", p["tabla"], fila.get(t["pk"][0]) if t["pk"] else "", {"valores": p.get("valores")})
    return {"fila": seguro(fila)}


def actualizar(p, usuario):
    t = tabla_valida(p["tabla"])
    if t["solo_lectura"] or len(t["pk"]) != 1:
        raise Rechazo("no se puede editar esta tabla")
    campos, marcas, args = columnas_escribibles(t, p.get("valores") or {})
    if not campos:
        raise Rechazo("no hay cambios")
    sets = sql.SQL(", ").join(sql.SQL("{} = {}").format(c, m) for c, m in zip(campos, marcas))
    r = filas(sql.SQL("update {} set {} where {} = %s returning *").format(sql.Identifier(p["tabla"]), sets, sql.Identifier(t["pk"][0])), args + [p["id"]])
    if not r:
        raise Rechazo("no existe")
    bitacora(usuario, "actualizar", p["tabla"], p["id"], {"valores": p.get("valores")})
    return {"fila": seguro(r[0])}


def borrar(p, usuario):
    t = tabla_valida(p["tabla"])
    if not t["puede_borrar"] or len(t["pk"]) != 1:
        raise Rechazo("en esta tabla no se borra: cambia su estado (archivar) para conservar el historial")
    filas(sql.SQL("delete from {} where {} = %s returning 1").format(sql.Identifier(p["tabla"]), sql.Identifier(t["pk"][0])), (p["id"],))
    bitacora(usuario, "borrar", p["tabla"], p["id"], {})
    return {"borrado": True}


# ============================== tablero ==============================
def tablero(_p):
    cuenta = lambda tabla, col: seguro(filas(sql.SQL("select {} as clave, count(*) as n from {} group by 1 order by 2 desc").format(sql.Identifier(col), sql.Identifier(tabla))))
    db = mongo()
    return {
        "totales": filas("""select (select count(*) from clientes) as clientes, (select count(*) from propiedades where eliminada_en is null) as propiedades,
                                   (select count(*) from tareas where estado <> 'completada') as tareas_abiertas,
                                   (select count(*) from aprobaciones where estado in ('pendiente','en_espera')) as aprobaciones_abiertas,
                                   (select count(*) from reuniones where estado = 'agendada' and inicio >= now()) as reuniones_proximas,
                                   (select count(*) from documentos) as documentos""")[0],
        "clientes_por_etapa": cuenta("clientes", "etapa"), "propiedades_por_estado": seguro(filas("select estado as clave, count(*) as n from propiedades where eliminada_en is null group by 1 order by 2 desc")),
        "tareas_por_prioridad": seguro(filas("select prioridad as clave, count(*) as n from tareas where estado <> 'completada' group by 1 order by 2 desc")),
        "tareas_vencidas": filas("select count(*) as n from tareas where estado <> 'completada' and vence_en < now()")[0]["n"],
        "conocimiento": {"total": db.conocimiento.count_documents({}), "vigentes": db.conocimiento.count_documents({"vigente": True}),
                         "por_marca": list(db.conocimiento.aggregate([{"$group": {"_id": "$marca", "n": {"$sum": 1}}}, {"$sort": {"n": -1}}])),
                         "propiedades_con_detalle": db.propiedades_detalle.count_documents({})},
        "bitacora": seguro(filas("select ts, actor, accion, entidad, entidad_id from bitacora order by ts desc limit 12")),
    }


# ============================== Mongo: conocimiento ==============================
def doc_json(d):
    d = dict(d)
    d["id"] = str(d.pop("_id"))
    d.pop("embedding", None)
    return seguro(d)


def kb_listar(p):
    c = mongo().conocimiento
    filtro = {}
    if p.get("marca"):
        filtro["marca"] = p["marca"]
    if p.get("visibilidad"):
        filtro["visibilidad"] = p["visibilidad"]
    if p.get("vigente") in (True, False):
        filtro["vigente"] = p["vigente"]
    q = (p.get("q") or "").strip()
    if q:
        pipeline = [{"$vectorSearch": {"index": "conocimiento_vec", "path": "embedding", "queryVector": embedding(q), "numCandidates": 150, "limit": 30,
                                       **({"filter": {k: v for k, v in filtro.items() if k in ("marca", "visibilidad", "vigente")}} if filtro else {})}},
                    {"$project": {"embedding": 0}}]
        docs = list(c.aggregate(pipeline))
    else:
        pag = max(1, int(p.get("pagina", 1)))
        docs = list(c.find(filtro, {"embedding": 0}).sort("ts", -1).skip((pag - 1) * 25).limit(25))
    return {"docs": [doc_json(d) for d in docs], "total": c.count_documents(filtro)}


def kb_guardar(p, usuario):
    c = mongo().conocimiento
    marca = p.get("marca") if p.get("marca") in ("construccion", "investment", "associates", "global") else "global"
    vis = p.get("visibilidad") if p.get("visibilidad") in ("cliente", "interno", "confidencial") else "interno"
    titulo, contenido = str(p.get("titulo", "")).strip()[:200], str(p.get("contenido", "")).strip()
    if not titulo or not contenido:
        raise Rechazo("falta titulo o contenido")
    etiquetas = [e.strip().lower()[:40] for e in (p.get("etiquetas") or []) if str(e).strip()][:10]
    campos = {"marca": marca, "visibilidad": vis, "titulo": titulo, "contenido": contenido, "etiquetas": etiquetas, "vigente": bool(p.get("vigente", True))}
    if p.get("id"):
        previo = c.find_one({"_id": ObjectId(p["id"])}, {"titulo": 1, "contenido": 1})
        if not previo:
            raise Rechazo("no existe")
        if previo["titulo"] != titulo or previo["contenido"] != contenido:
            campos["embedding"] = embedding(f"{titulo}\n{contenido}")
        c.update_one({"_id": ObjectId(p["id"])}, {"$set": campos})
        id_ = p["id"]
    else:
        campos.update({"embedding": embedding(f"{titulo}\n{contenido}"), "creado_por": f"crm ({usuario})", "ts": datetime.now(timezone.utc)})
        id_ = str(c.insert_one(campos).inserted_id)
    bitacora(usuario, "kb_guardar", "conocimiento", id_, {"titulo": titulo, "visibilidad": vis, "vigente": campos["vigente"]})
    return {"id": id_}


def kb_borrar(p, usuario):
    mongo().conocimiento.delete_one({"_id": ObjectId(p["id"])})
    bitacora(usuario, "kb_borrar", "conocimiento", p["id"], {})
    return {"borrado": True}


# ============================== Mongo: detalle flexible de propiedades ==============================
def prop_detalle(p):
    db = mongo()
    d = db.propiedades_detalle.find_one({"propiedad_id": int(p["propiedad_id"])}) or {}
    campos = {k: {**v, "dato_al": v.get("dato_al")} for k, v in (d.get("campos") or {}).items()}
    cat = list(db.catalogo_campos.find({"activo": True}, {"_id": 0}).sort("clave", 1))
    return {"campos": seguro(campos), "catalogo": seguro(cat), "notas": seguro(d.get("notas", []))}


def prop_campo(p, usuario):
    db = mongo()
    clave = str(p.get("clave", "")).strip().lower()
    if not re.fullmatch(r"[a-z][a-z0-9_]{1,59}", clave):
        raise Rechazo("la clave debe ser minusculas, numeros y guion bajo (2 a 60)")
    if not str(p.get("fuente", "")).strip():
        raise Rechazo("todo dato lleva su fuente")
    pid = int(p["propiedad_id"])
    if p.get("borrar"):
        db.propiedades_detalle.update_one({"propiedad_id": pid}, {"$unset": {f"campos.{clave}": ""}})
    else:
        if not db.catalogo_campos.find_one({"clave": clave}):  # campo nuevo: nace interno
            db.catalogo_campos.insert_one({"clave": clave, "etiqueta": p.get("etiqueta") or clave.replace("_", " ").capitalize(), "tipo_dato": "texto",
                                           "aplica_a": ["lote", "casa", "otro"], "visibilidad": "interno", "activo": True})
        tipo = (filas("select tipo from propiedades where id = %s", (pid,)) or [{"tipo": "lote"}])[0]["tipo"]
        db.propiedades_detalle.update_one(
            {"propiedad_id": pid},
            {"$set": {f"campos.{clave}": {"valor": p.get("valor"), "fuente": str(p["fuente"])[:200], "dato_al": datetime.now(timezone.utc), "verificado": bool(p.get("verificado"))},
                      "propiedad_id": pid, "tipo": tipo}}, upsert=True)
    bitacora(usuario, "propiedad_campo", "propiedades_detalle", pid, {"clave": clave, "borrar": bool(p.get("borrar"))})
    return {"ok": True}


def catalogo(p, usuario):
    db = mongo()
    if p.get("guardar"):
        c = p["guardar"]
        clave = str(c.get("clave", "")).strip().lower()
        if not re.fullmatch(r"[a-z][a-z0-9_]{1,59}", clave):
            raise Rechazo("clave no valida")
        vis = c.get("visibilidad") if c.get("visibilidad") in ("cliente", "interno", "confidencial") else "interno"
        db.catalogo_campos.update_one({"clave": clave}, {"$set": {"etiqueta": c.get("etiqueta") or clave, "tipo_dato": c.get("tipo_dato", "texto"), "visibilidad": vis,
                                                                  "activo": bool(c.get("activo", True)), "aplica_a": c.get("aplica_a") or ["lote", "casa", "otro"]}}, upsert=True)
        bitacora(usuario, "catalogo_guardar", "catalogo_campos", clave, {"visibilidad": vis})
    return {"catalogo": seguro(list(db.catalogo_campos.find({}, {"_id": 0}).sort("clave", 1)))}


# ============================== documentos y aprobaciones ==============================
def subir_url(p, usuario):
    """Enlace firmado (10 min) para que el navegador suba el archivo directo a S3 bajo documentos/."""
    nombre = re.sub(r"[^\w .()\-]", "", str(p.get("nombre", "")))[:80]
    tipo = str(p.get("tipo") or "application/octet-stream")[:100]
    if not nombre:
        raise Rechazo("el archivo no tiene un nombre valido")
    clave = f"documentos/{uuid.uuid4().hex[:8]}-{nombre}"
    url = _s3.generate_presigned_url("put_object", Params={"Bucket": BUCKET, "Key": clave, "ContentType": tipo}, ExpiresIn=600)
    bitacora(usuario, "subir_documento", "documentos", clave, {"nombre": nombre})
    return {"url": url, "s3_key": clave}


def descargar(p, usuario):
    r = filas("select titulo, s3_key from documentos where id = %s", (p["id"],))
    if not r:
        raise Rechazo("no existe ese documento")
    nombre = r[0]["s3_key"].rsplit("/", 1)[-1].split("-", 1)[-1]
    url = _s3.generate_presigned_url("get_object", Params={"Bucket": BUCKET, "Key": r[0]["s3_key"], "ResponseContentDisposition": f'attachment; filename="{nombre}"'}, ExpiresIn=600)
    bitacora(usuario, "descargar_documento", "documentos", p["id"], {})
    return {"url": url}


def resolver(p, usuario):
    """Aprueba o rechaza una solicitud dejando quien y cuando."""
    if p.get("decision") not in ("aprobada", "rechazada"):
        raise Rechazo("decision no valida")
    quien = filas("select id, nombre, avisa_a_directora, puede_aprobar from usuarios where id = %s", (p.get("usuario_id"),))
    if not quien or not quien[0]["puede_aprobar"]:
        raise Rechazo("elige quien esta decidiendo (debe poder aprobar)")
    r = filas("update aprobaciones set estado = %s, resuelta_por = %s, resuelta_en = now() where id = %s and estado in ('pendiente', 'en_espera') returning id",
              (p["decision"], quien[0]["id"], p["id"]))
    if not r:
        raise Rechazo("esa solicitud ya estaba resuelta o no existe")
    bitacora(usuario, p["decision"], "aprobaciones", p["id"], {"decide": quien[0]["nombre"]})
    return {"ok": True, "avisar_a_directora": quien[0]["avisa_a_directora"]}


ACCIONES = {
    "subir_url": subir_url, "descargar": descargar, "resolver": resolver,
    "meta": lambda p, u: {"tablas": meta()}, "listar": lambda p, u: listar(p), "obtener": lambda p, u: obtener(p), "opciones": lambda p, u: opciones(p),
    "relacionados": lambda p, u: relacionados(p), "crear": crear, "actualizar": actualizar, "borrar": borrar, "tablero": lambda p, u: tablero(p),
    "kb_listar": lambda p, u: kb_listar(p), "kb_guardar": kb_guardar, "kb_borrar": kb_borrar, "prop_detalle": lambda p, u: prop_detalle(p),
    "prop_campo": prop_campo, "catalogo": catalogo,
}


def _resp(codigo, cuerpo):
    return {"statusCode": codigo, "headers": {"Content-Type": "application/json"}, "body": json.dumps(cuerpo, ensure_ascii=False, default=str)}


def lambda_handler(event, _ctx):
    try:
        claims = event["requestContext"]["authorizer"]["jwt"]["claims"]
        usuario = claims.get("email") or claims["sub"]
    except KeyError:
        return _resp(401, {"error": "sin identidad"})
    try:
        p = json.loads(event.get("body") or "{}")
        f = ACCIONES.get(p.get("accion"))
        if not f:
            return _resp(400, {"error": "accion desconocida"})
        return _resp(200, f(p, usuario))
    except Rechazo as e:
        return _resp(400, {"error": str(e)})
    except psycopg.errors.IntegrityError as e:  # llaves, checks, unicos: se explican en lugar de fallar en seco
        return _resp(400, {"error": f"La base no acepta esos datos: {e.diag.message_primary or 'restriccion violada'}"
                                    + (f" ({e.diag.constraint_name})" if e.diag.constraint_name else "")})
    except (psycopg.errors.InvalidTextRepresentation, psycopg.errors.DatatypeMismatch, psycopg.errors.NumericValueOutOfRange,
            psycopg.errors.InvalidDatetimeFormat, json.JSONDecodeError, ValueError) as e:
        return _resp(400, {"error": f"Algun valor no tiene el formato correcto: {str(e)[:160]}"})
    except Exception as e:
        print("crm error:", repr(e))
        return _resp(500, {"error": "no se pudo completar la operacion"})
