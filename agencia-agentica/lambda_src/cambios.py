"""Herramientas de MODIFICACION del asistente.

Si la persona pide un cambio, se hace de una vez y se puede revertir con "deshacer".
Solo queda pendiente de un "si" cuando: se va a borrar algo, afecta mas de 15 registros, en ese turno se leyo correo o un adjunto
(para que un texto de terceros no mueva datos) o el mensaje es una pregunta y no una orden.
Borrar una propiedad la oculta (eliminada_en): nada se destruye. Cada cambio guarda el valor anterior.
"""
import re
from datetime import datetime, timedelta, timezone

import psycopg
from bson import ObjectId
from psycopg import sql

pg = mongo = filas = bitacora = None  # los entrega asistente.py

INTENCION = re.compile(r"\b(cambi\w*|actualiz\w*|actualic\w*|modific\w*|corrig\w*|correg\w*|pon\w*|marc\w*|cre[aáeé]\w*|agreg\w*|añad\w*|registr\w*|asign\w*|complet\w*|"
                       r"termin\w*|sub[eií]\w*|baj[aeé]\w*|agend\w*|guard\w*|anot\w*|pas[aeé]\w*|retir[aeé]\w*|apart\w*|reprogram\w*|solicit\w*|ped\w*|pid\w*|borr\w*|elimin\w*|quit\w*|suprim\w*|deshac\w*|deshaz\w*|restaur\w*|recuper\w*|archiv\w*|olvid\w*|recuerd\w*|siempre)", re.I)
CONFIRMA = re.compile(r"^\W*(s[ií]\b|dale\b|ok\b|okay\b|listo\b|adelante\b|confirm\w*|correcto\b|de una\b|h[aá]zlo\b|apl[ií]c\w*|c[aá]mbi\w*)", re.I)
NIEGA = re.compile(r"^\W*no\b|\bno\b[^.,;]{0,25}\b(cambi\w*|apliqu\w*|apl[ií]c\w*|hag\w*|actualic\w*)", re.I)


class Rechazo(Exception):
    pass


def _limpio(d):
    return {k: v for k, v in d.items() if v not in (None, "")}


def _usuario_id(nombre):
    r = filas("select id from usuarios where nombre ilike %s and activo order by id limit 2", (f"%{nombre.strip()}%",))
    if len(r) != 1:
        raise Rechazo(f"no encontre un unico usuario del equipo llamado {nombre}")
    return r[0]["id"]


def _marca_id(slug):
    r = filas("select id from marcas where slug = %s", (slug,))
    if not r:
        raise Rechazo("marca no valida: construccion, investment o associates")
    return r[0]["id"]


def _fecha(texto):
    try:
        return datetime.fromisoformat(str(texto).replace("Z", "+00:00"))
    except ValueError:
        raise Rechazo("la fecha debe ir como AAAA-MM-DDTHH:MM")


# ------------------------------ aplicar ------------------------------
def _update(tabla, ids, valores):
    sets = sql.SQL(", ").join(sql.SQL("{} = %s").format(sql.Identifier(c)) for c in valores)
    cols = sql.SQL(", ").join(sql.Identifier(c) for c in valores)
    antes = filas(sql.SQL("select id, {} from {} where id = any(%s)").format(cols, sql.Identifier(tabla)), (ids,))
    r = filas(sql.SQL("update {} set {} where id = any(%s) returning id").format(sql.Identifier(tabla), sets), (*valores.values(), ids))
    return len(r), antes


def _insert(tabla, valores):
    q = sql.SQL("insert into {} ({}) values ({}) returning id").format(
        sql.Identifier(tabla), sql.SQL(", ").join(map(sql.Identifier, valores)), sql.SQL(", ").join(sql.Placeholder() * len(valores)))
    return filas(q, tuple(valores.values()))[0]["id"]


def _notas_de(referencias, vigentes):
    """Archiva (o recupera) la ficha de texto de cada propiedad en la base de conocimiento."""
    for ref in referencias:
        mongo().conocimiento.update_many({"titulo": {"$regex": "^Propiedad " + re.escape(ref) + " "}}, {"$set": {"vigente": vigentes}})


def poner_datos(db, propiedad_id, tipo, datos, fuente):
    """Agrega o reemplaza campos flexibles SIN tocar los demas. Un campo nuevo nace como interno."""
    ahora = datetime.now(timezone.utc)
    for clave in datos:
        db.catalogo_campos.update_one({"clave": clave}, {"$setOnInsert": {"clave": clave, "etiqueta": clave.replace("_", " ").capitalize(), "tipo_dato": "texto",
                                      "aplica_a": ["lote", "casa", "otro"], "visibilidad": "interno", "activo": True}}, upsert=True)
    nuevos = {f"campos.{k}": {"valor": v, "fuente": fuente, "dato_al": ahora, "verificado": False} for k, v in datos.items()}
    db.propiedades_detalle.update_one({"propiedad_id": propiedad_id}, {"$set": {"propiedad_id": propiedad_id, "tipo": tipo, **nuevos}}, upsert=True)


def _aplicar(tipo, d, usuario):
    """Ejecuta el cambio. Devuelve (resultado, como_deshacerlo o None)."""
    antes, deshacer = [], None
    if tipo == "propiedades":
        n, antes = _update("propiedades", d["ids"], d["valores"])
        res, deshacer = {"propiedades_actualizadas": n}, {"tabla": "propiedades", "filas": antes}
    elif tipo == "eliminar_propiedades":
        filas("update propiedades set eliminada_en = now() where id = any(%s) returning id", (d["ids"],))
        _notas_de(d["referencias"], False)
        res, deshacer = {"propiedades_borradas": d["referencias"]}, {"restaurar": d["ids"], "referencias": d["referencias"]}
    elif tipo == "correos_papelera":
        import correo
        r = correo.a_papelera_en_bloque(**d)
        bitacora(usuario, "correo_papelera_en_bloque", {k: r[k] for k in ("movidos", "por_buzon", "fallos")}, True)
        if r["fallos"] and not r["movidos"]:
            raise Rechazo("no se pudo mover: " + "; ".join(r["fallos"][:2]))
        return r, None
    elif tipo == "video":
        import marketing
        return marketing.lanzar_video(d, usuario), None
    elif tipo == "dato_propiedad":
        db = mongo()
        previo = (db.propiedades_detalle.find_one({"propiedad_id": d["propiedad_id"]}) or {}).get("campos", {})
        poner_datos(db, d["propiedad_id"], d["tipo_propiedad"], d["datos"], d["fuente"])
        res, deshacer = {"datos_guardados": list(d["datos"])}, {"detalle": d["propiedad_id"], "campos": {k: previo.get(k) for k in d["datos"]}}
    elif tipo == "propiedad_nueva":
        id_ = _insert("propiedades", d["valores"])
        res, deshacer = {"propiedad_creada": d["valores"]["referencia"], "id": id_}, {"ocultar": [id_]}
    elif tipo == "nota":
        from asistente import embedding  # mismo modelo con el que se creo el indice
        col = mongo().conocimiento
        nota = col.find_one({"_id": ObjectId(d["id"])}, {"titulo": 1, "contenido": 1, "vigente": 1})
        if not nota:
            raise Rechazo("no existe esa nota")
        valores = dict(d["valores"])
        if "contenido" in valores or "titulo" in valores:
            valores["embedding"] = embedding(f"{valores.get('titulo', nota['titulo'])}\n{valores.get('contenido', nota['contenido'])}")
        col.update_one({"_id": nota["_id"]}, {"$set": valores})
        res = {"nota_actualizada": d["id"]}
    elif tipo in ("cliente_nuevo", "contacto_nuevo", "reunion", "aprobacion"):
        tabla = {"cliente_nuevo": "clientes", "contacto_nuevo": "contactos", "reunion": "reuniones", "aprobacion": "aprobaciones"}[tipo]
        res = {"creado_en": tabla, "id": _insert(tabla, d["valores"])}
    else:  # cliente | contacto | tarea
        tabla = {"cliente": "clientes", "contacto": "contactos", "tarea": "tareas"}[tipo]
        n, antes = _update(tabla, [d["id"]], d["valores"])
        if not n:
            raise Rechazo("no existe ese registro")
        res, deshacer = {"actualizado": d["id"]}, {"tabla": tabla, "filas": antes}
    bitacora(usuario, "cambio_" + tipo, {"datos": {k: str(v)[:500] for k, v in d.items()}, "antes": [{k: str(v) for k, v in a.items()} for a in antes][:40]}, True)
    return res, deshacer


def _hacer(ctx, tipo, datos, resumen):
    res, deshacer = _aplicar(tipo, datos, ctx["usuario"])
    if deshacer:
        mongo().cambios_hechos.insert_one({"usuario_ref": ctx["ref"], "resumen": resumen, "deshacer": deshacer, "ts": datetime.now(timezone.utc), "revertido": False})
    return res


def _decidir(ctx, tipo, datos, resumen, delicado=False):
    dicho = ctx.get("pregunta", "").strip()
    es_pregunta = dicho.endswith("?") and not INTENCION.search(dicho)
    if not (delicado or ctx.get("externo") or es_pregunta or NIEGA.search(dicho)):
        return {"aplicado": True, "cambio": resumen, **_hacer(ctx, tipo, datos, resumen), "nota": "La persona puede revertirlo diciendo 'deshacer'."}
    col = mongo().cambios_pendientes
    col.update_many({"usuario_ref": ctx["ref"], "estado": "pendiente", "ts": {"$lt": ctx["inicio"]}}, {"$set": {"estado": "reemplazado"}})
    col.insert_one({"usuario_ref": ctx["ref"], "tipo": tipo, "datos": datos, "resumen": resumen, "estado": "pendiente", "ts": datetime.now(timezone.utc)})
    return {"aplicado": False, "se_va_a_cambiar": resumen, "siguiente_paso": "Aun NO se hizo. Muestra esto; la persona responde 'si' o pulsa el boton. No vuelvas a llamar esta herramienta."}


def pendientes(ref, antes_de=None):
    filtro = {"usuario_ref": ref, "estado": "pendiente", "ts": {"$gt": datetime.now(timezone.utc) - timedelta(minutes=30)}}
    if antes_de:
        filtro["ts"]["$lt"] = antes_de
    return list(mongo().cambios_pendientes.find(filtro).sort("ts", 1))


def aplicar_pendientes(ref, usuario, antes_de=None):
    col, hechos = mongo().cambios_pendientes, []
    for c in pendientes(ref, antes_de):
        if not col.find_one_and_update({"_id": c["_id"], "estado": "pendiente"}, {"$set": {"estado": "aplicando"}}):
            continue
        try:
            _hacer({"ref": ref, "usuario": usuario}, c["tipo"], c["datos"], c["resumen"])
            col.update_one({"_id": c["_id"]}, {"$set": {"estado": "aplicado"}})
            hechos.append(c["resumen"])
        except Exception:
            col.update_one({"_id": c["_id"]}, {"$set": {"estado": "fallido"}})
            raise
    return hechos


def cancelar_pendientes(ref):
    return mongo().cambios_pendientes.update_many({"usuario_ref": ref, "estado": "pendiente"}, {"$set": {"estado": "cancelado"}}).modified_count


def deshacer_ultimo(ref, usuario):
    c = mongo().cambios_hechos.find_one_and_update(
        {"usuario_ref": ref, "revertido": False, "ts": {"$gt": datetime.now(timezone.utc) - timedelta(hours=24)}}, {"$set": {"revertido": True}}, sort=[("ts", -1)])
    if not c:
        return None
    d = c["deshacer"]
    if "tabla" in d:
        for fila in d["filas"]:
            valores = {k: v for k, v in fila.items() if k != "id"}
            _update(d["tabla"], [fila["id"]], valores)
    elif "restaurar" in d:
        filas("update propiedades set eliminada_en = null where id = any(%s) returning id", (d["restaurar"],))
        _notas_de(d["referencias"], True)
    elif "ocultar" in d:
        filas("update propiedades set eliminada_en = now() where id = any(%s) returning id", (d["ocultar"],))
    else:
        db = mongo()
        for clave, valor in d["campos"].items():
            cambio = {"$set": {f"campos.{clave}": valor}} if valor else {"$unset": {f"campos.{clave}": ""}}
            db.propiedades_detalle.update_one({"propiedad_id": d["detalle"]}, cambio)
    bitacora(usuario, "cambio_deshecho", {"cambio": c["resumen"]}, True)
    return c["resumen"]


def confirmar_cambio(_ctx=None, **_):
    ctx = _ctx or {}
    dicho = ctx.get("pregunta", "")
    if len(dicho) > 60 or NIEGA.search(dicho) or not CONFIRMA.search(dicho):
        return {"aplicado": False, "motivo": "La persona no ha confirmado en este mensaje."}
    hechos = aplicar_pendientes(ctx["ref"], ctx["usuario"], ctx["inicio"])
    return {"aplicado": bool(hechos), "cambios": hechos} if hechos else {"aplicado": False, "motivo": "No hay cambios pendientes."}


def deshacer_cambio(_ctx=None, **_):
    r = deshacer_ultimo(_ctx["ref"], _ctx["usuario"])
    return {"aplicado": True, "revertido": r} if r else {"aplicado": False, "motivo": "No hay cambios recientes que revertir."}


def eliminar_propiedades(referencias, _ctx=None, **_):
    refs = [str(r).upper() for r in (referencias or [])]
    props = filas("select id, referencia from propiedades where upper(referencia) = any(%s) and eliminada_en is null order by referencia", (refs,))
    if not props:
        raise Rechazo("no encontre esas referencias")
    nombres = [p["referencia"] for p in props]
    return _decidir(_ctx, "eliminar_propiedades", {"ids": [p["id"] for p in props], "referencias": nombres},
                    f"BORRAR {len(props)} propiedad(es): {', '.join(nombres)}. Dejan de aparecer; se puede deshacer.", delicado=True)


def guardar_preferencia(texto, _ctx=None, **_):
    texto = str(texto).strip()[:500]
    if _ctx.get("externo"):
        raise Rechazo("no guardo preferencias en un turno donde lei correo o archivos")
    col = mongo().preferencias
    col.update_one({"texto": texto}, {"$set": {"texto": texto, "activa": True, "creado_por": _ctx["usuario"], "ts": datetime.now(timezone.utc)}}, upsert=True)
    return {"aplicado": True, "preferencia_guardada": texto}


def olvidar_preferencia(texto, _ctx=None, **_):
    r = mongo().preferencias.update_many({"activa": True, "texto": {"$regex": re.escape(str(texto).strip()[:200]), "$options": "i"}}, {"$set": {"activa": False}})
    return {"aplicado": bool(r.modified_count), "olvidadas": r.modified_count}


def preferencias():
    return [p["texto"] for p in mongo().preferencias.find({"activa": True}).sort("ts", 1).limit(30)]


# ------------------------------ herramientas ------------------------------
def modificar_propiedades(referencias=None, todas=False, estado_actual=None, estado_us=None, marca=None, nuevo_estado=None, precio_lista=None,
                          precio_contado=None, entrada_usd=None, tasa_pct=None, plazo_max_meses=None, titular=None, _ctx=None, **_):
    valores = _limpio({"estado": nuevo_estado, "precio_lista": precio_lista, "precio_contado": precio_contado, "entrada_usd": entrada_usd,
                       "tasa_pct": tasa_pct, "plazo_max_meses": plazo_max_meses, "titular": titular})
    if not valores:
        raise Rechazo("indica que cambiar (estado, precio, entrada, tasa, plazo o titular)")
    cond, args = ["p.eliminada_en is null"], []
    if referencias:
        cond.append("upper(p.referencia) = any(%s)"); args.append([str(r).upper() for r in referencias])
    if estado_actual:
        cond.append("p.estado = %s"); args.append(estado_actual)
    if estado_us:
        cond.append("p.estado_us = %s"); args.append(estado_us.upper()[:2])
    if marca:
        cond.append("p.marca_vendedora_id = %s"); args.append(_marca_id(marca))
    if len(cond) == 1 and not todas:
        raise Rechazo("indica cuales propiedades: referencias, un filtro o todas=true")
    if "estado" in valores:  # solo las que de verdad cambian
        if len(valores) == 1:
            cond.append("p.estado <> %s"); args.append(valores["estado"])
    donde = ("where " + " and ".join(cond)) if cond else ""
    props = filas(f"select p.id, p.referencia, p.estado, p.precio_lista from propiedades p {donde} order by p.referencia", args)
    if not props:
        return {"aplicado": False, "motivo": "Ninguna propiedad necesita ese cambio."}
    cambio = ", ".join(f"{k} → {v}" for k, v in valores.items())
    resumen = f"{len(props)} propiedad(es): {', '.join(p['referencia'] for p in props)}. Cambio: {cambio}."
    if valores.get("estado") == "disponible":
        sin = [p["referencia"] for p in props if p["precio_lista"] is None and "precio_lista" not in valores]
        if sin:
            resumen += f" Ojo: {len(sin)} quedarian disponibles SIN precio ({', '.join(sin)})."
    return _decidir(_ctx, "propiedades", {"ids": [p["id"] for p in props], "valores": valores}, resumen, delicado=len(props) > 15)


def poner_datos(db, propiedad_id, tipo, datos, fuente):
    """Agrega o reemplaza campos flexibles SIN tocar los demas. Un campo nuevo nace como interno."""
    ahora = datetime.now(timezone.utc)
    for clave in datos:
        db.catalogo_campos.update_one({"clave": clave}, {"$setOnInsert": {"clave": clave, "etiqueta": clave.replace("_", " ").capitalize(), "tipo_dato": "texto",
                                      "aplica_a": ["lote", "casa", "otro"], "visibilidad": "interno", "activo": True}}, upsert=True)
    cambios_ = {f"campos.{k}": {"valor": v, "fuente": fuente, "dato_al": ahora, "verificado": False} for k, v in datos.items()}
    db.propiedades_detalle.update_one({"propiedad_id": propiedad_id}, {"$set": {"propiedad_id": propiedad_id, "tipo": tipo, **cambios_}}, upsert=True)


def _clave(texto):
    clave = str(texto).strip().lower().replace(" ", "_")
    if not re.fullmatch(r"[a-z][a-z0-9_]{1,59}", clave):
        raise Rechazo("la clave va en minusculas sin tildes, por ejemplo impuestos_2026")
    return clave


def crear_propiedad(referencia, marca, titular=None, tipo="lote", estado="retirado", estado_us=None, condado=None, precio_lista=None, _ctx=None, **_):
    if filas("select 1 from propiedades where upper(referencia) = upper(%s)", (referencia,)):
        raise Rechazo("ya existe una propiedad con esa referencia")
    v = _limpio({"referencia": str(referencia).strip().upper(), "marca_vendedora_id": _marca_id(marca), "titular": titular or "NO CONFIRMADO", "tipo": tipo,
                 "estado": estado, "estado_us": (estado_us or "").upper()[:2] or None, "condado": condado, "precio_lista": precio_lista})
    return _decidir(_ctx, "propiedad_nueva", {"valores": v}, f"Propiedad nueva {v['referencia']} ({marca}, {estado}, {condado or 'sin condado'})")


def actualizar_nota(nota_id, titulo=None, contenido=None, vigente=None, _ctx=None, **_):
    v = {k: x for k, x in {"titulo": titulo, "contenido": contenido, "vigente": vigente}.items() if x not in (None, "")}
    nota = mongo().conocimiento.find_one({"_id": ObjectId(nota_id)}, {"titulo": 1})
    if not v or not nota:
        raise Rechazo("indica una nota que exista (usa buscar_conocimiento) y que cambiar")
    que = "archivarla" if v.get("vigente") is False else "cambiar " + ", ".join(v)
    return _decidir(_ctx, "nota", {"id": nota_id, "valores": v}, f"Nota «{nota['titulo']}»: {que}")


def guardar_dato_propiedad(referencia, clave=None, valor=None, fuente=None, datos=None, _ctx=None, **_):
    pares = {_clave(k): str(x)[:1000] for k, x in (datos or {}).items()}
    if clave and valor not in (None, ""):
        pares[_clave(clave)] = str(valor)[:1000]
    if not pares or len(pares) > 30:
        raise Rechazo("indica entre 1 y 30 datos (clave y valor)")
    r = filas("select id, tipo from propiedades where upper(referencia) = upper(%s)", (referencia,))
    if not r:
        raise Rechazo("no existe esa referencia")
    d = {"propiedad_id": r[0]["id"], "tipo_propiedad": r[0]["tipo"], "datos": pares, "fuente": str(fuente or f"indicado por {_ctx['usuario']} en el chat")[:200]}
    return _decidir(_ctx, "dato_propiedad", d, f"{referencia}: " + "; ".join(f"{k} = {v}" for k, v in pares.items()))


def _repetido(tabla, email, telefono):
    """Evita la misma persona dos veces: mismo correo o mismo telefono (solo digitos)."""
    digitos = re.sub(r"\D", "", telefono or "")
    r = filas(sql.SQL("select id, nombre from {} where (%s <> '' and lower(email) = lower(%s)) or (%s <> '' and regexp_replace(coalesce(telefono, ''), '\\D', '', 'g') = %s) limit 1").format(sql.Identifier(tabla)),
              (email or "", email or "", digitos, digitos))
    if r:
        raise Rechazo(f"ya existe en {tabla}: {r[0]['nombre']} (id {r[0]['id']}). Actualizalo en lugar de crear otro.")


def crear_contacto(nombre, tipo=None, email=None, telefono=None, empresa=None, cargo=None, pais=None, idioma=None, notas=None, marca=None, _ctx=None, **_):
    _repetido("contactos", email, telefono)
    v = _limpio({"nombre": nombre, "tipo": tipo, "email": email, "telefono": telefono, "empresa": empresa, "cargo": cargo, "pais": pais, "idioma": idioma, "notas": notas})
    if marca:
        v["marca_id"] = _marca_id(marca)
    return _decidir(_ctx, "contacto_nuevo", {"valores": v}, f"Contacto nuevo: {nombre} ({v.get('tipo', 'otro')})")


def actualizar_contacto(contacto_id, nombre=None, tipo=None, email=None, telefono=None, empresa=None, cargo=None, pais=None, notas=None, _ctx=None, **_):
    v = _limpio({"nombre": nombre, "tipo": tipo, "email": email, "telefono": telefono, "empresa": empresa, "cargo": cargo, "pais": pais, "notas": notas})
    r = filas("select nombre from contactos where id = %s", (int(contacto_id),))
    if not v or not r:
        raise Rechazo("indica un contacto que exista y que cambiar")
    return _decidir(_ctx, "contacto", {"id": int(contacto_id), "valores": v}, f"{r[0]['nombre']}: " + ", ".join(f"{k} → {x}" for k, x in v.items()))


def contacto_a_cliente(contacto_id, _ctx=None, **_):
    r = filas("select * from contactos where id = %s", (int(contacto_id),))
    if not r:
        raise Rechazo("no existe ese contacto")
    c = r[0]
    if c["cliente_id"]:
        raise Rechazo("ese contacto ya es cliente")
    if not (c["email"] or c["telefono"]):
        raise Rechazo("para ser cliente necesita correo o telefono")
    _repetido("clientes", c["email"], c["telefono"])
    v = _limpio({"nombre": c["nombre"], "email": c["email"], "telefono": c["telefono"], "pais": c["pais"], "idioma": c["idioma"], "etapa": "cliente", "marca_origen_id": c["marca_id"]})
    res = _decidir(_ctx, "cliente_nuevo", {"valores": v}, f"{c['nombre']} pasa de contacto a cliente")
    if res.get("aplicado"):
        filas("update contactos set cliente_id = %s where id = %s returning id", (res["id"], c["id"]))
    return res


def crear_cliente(nombre, email=None, telefono=None, pais=None, idioma=None, etapa=None, marca=None, _ctx=None, **_):
    if not (email or telefono):
        raise Rechazo("un cliente necesita correo o telefono")
    _repetido("clientes", email, telefono)
    v = _limpio({"nombre": nombre, "email": email, "telefono": telefono, "pais": pais, "idioma": idioma, "etapa": etapa})
    if marca:
        v["marca_origen_id"] = _marca_id(marca)
    return _decidir(_ctx, "cliente_nuevo", {"valores": v}, f"Cliente nuevo: {nombre} ({email or telefono})")


def actualizar_cliente(cliente_id, nombre=None, email=None, telefono=None, pais=None, idioma=None, etapa=None, _ctx=None, **_):
    v = _limpio({"nombre": nombre, "email": email, "telefono": telefono, "pais": pais, "idioma": idioma, "etapa": etapa})
    r = filas("select nombre from clientes where id = %s", (int(cliente_id),))
    if not v or not r:
        raise Rechazo("indica un cliente que exista y que cambiar")
    return _decidir(_ctx, "cliente", {"id": int(cliente_id), "valores": v}, f"{r[0]['nombre']}: " + ", ".join(f"{k} → {x}" for k, x in v.items()))


def actualizar_tarea(tarea_id, estado=None, prioridad=None, vence_en=None, titulo=None, asignado_a=None, _ctx=None, **_):
    v = _limpio({"estado": estado, "prioridad": prioridad, "titulo": titulo})
    if vence_en:
        v["vence_en"] = _fecha(vence_en)
    if asignado_a:
        v["asignado_a"] = _usuario_id(asignado_a)
    if estado == "completada":
        v["completada_en"] = datetime.now(timezone.utc)
    r = filas("select titulo from tareas where id = %s", (int(tarea_id),))
    if not v or not r:
        raise Rechazo("indica una tarea que exista y que cambiar")
    visible = ", ".join(f"{k} → {x}" for k, x in {"estado": estado, "prioridad": prioridad, "vence": vence_en, "titulo": titulo, "asignado": asignado_a}.items() if x)
    return _decidir(_ctx, "tarea", {"id": int(tarea_id), "valores": v}, f"Tarea «{r[0]['titulo']}»: {visible}")


def crear_reunion(cliente_id, inicio, duracion_min=30, meet_url=None, marca=None, _ctx=None, **_):
    r = filas("select nombre from clientes where id = %s", (int(cliente_id),))
    if not r:
        raise Rechazo("ese cliente no existe; crealo primero")
    v = _limpio({"cliente_id": int(cliente_id), "inicio": _fecha(inicio), "duracion_min": int(duracion_min or 30), "meet_url": meet_url})
    if marca:
        v["marca_id"] = _marca_id(marca)
    return _decidir(_ctx, "reunion", {"valores": v}, f"Reunion con {r[0]['nombre']} el {inicio} ({duracion_min} min). Queda en la base; no crea el evento en Google Calendar.")


def solicitar_aprobacion(tipo, descripcion, _ctx=None, **_):
    if tipo not in ("publicacion", "gasto", "descuento", "otro"):
        tipo = "otro"
    v = {"tipo": tipo, "descripcion": str(descripcion)[:2000], "solicitada_por_agente": f"asistente (a pedido de {_ctx['usuario']})"}
    return _decidir(_ctx, "aprobacion", {"valores": v}, f"Solicitud de aprobacion ({tipo}): {descripcion}")


HERRAMIENTAS = {f.__name__: f for f in (modificar_propiedades, guardar_dato_propiedad, crear_cliente, actualizar_cliente, actualizar_tarea,
                                        crear_reunion, solicitar_aprobacion, confirmar_cambio, crear_propiedad, actualizar_nota,
                                        eliminar_propiedades, deshacer_cambio, guardar_preferencia, olvidar_preferencia,
                                        crear_contacto, actualizar_contacto, contacto_a_cliente)}


def _spec(nombre, descripcion, props=None, requeridos=None):
    return {"toolSpec": {"name": nombre, "description": descripcion, "inputSchema": {"json": {"type": "object", "properties": props or {}, "required": requeridos or []}}}}


S, N, B = {"type": "string"}, {"type": "number"}, {"type": "boolean"}
_E = lambda *v: {"type": "string", "enum": list(v)}
ESTADOS, ETAPAS, MARCA = _E("disponible", "apartado", "vendido", "retirado"), _E("nuevo", "contactado", "listo_reunion", "cliente", "inactivo"), _E("construccion", "investment", "associates")
SPECS = [
    _spec("modificar_propiedades", "MODIFICA propiedades (estado, precios, entrada, tasa, plazo, titular). Elige cuales por referencias, por filtro o todas=true. Una sola llamada sirve para muchas.",
          {"referencias": {"type": "array", "items": S}, "todas": B, "estado_actual": ESTADOS, "estado_us": S, "marca": MARCA, "nuevo_estado": ESTADOS,
           "precio_lista": N, "precio_contado": N, "entrada_usd": N, "tasa_pct": N, "plazo_max_meses": N, "titular": S}),
    _spec("guardar_dato_propiedad", "Agrega o corrige datos flexibles de una propiedad (acres, impuestos, HOA, direccion, parcela, notas, campos nuevos). Varios a la vez con datos={clave: valor}.",
          {"referencia": S, "datos": {"type": "object", "additionalProperties": S}, "clave": S, "valor": S, "fuente": S}, ["referencia"]),
    _spec("crear_propiedad", "CREA una propiedad nueva. Despues agrega sus datos con guardar_dato_propiedad.",
          {"referencia": S, "marca": _E("construccion", "investment", "associates"), "titular": S, "tipo": _E("lote", "casa", "otro"),
           "estado": _E("disponible", "apartado", "vendido", "retirado"), "estado_us": S, "condado": S, "precio_lista": N}, ["referencia", "marca"]),
    _spec("actualizar_nota", "Corrige o archiva (vigente=false) una nota de la base de conocimiento. El nota_id lo devuelve buscar_conocimiento.",
          {"nota_id": S, "titulo": S, "contenido": S, "vigente": B}, ["nota_id"]),
    _spec("crear_cliente", "CREA un cliente (necesita correo o telefono). No pidas ni guardes SSN, ITIN, datos bancarios ni de salud.",
          {"nombre": S, "email": S, "telefono": S, "pais": S, "idioma": S, "etapa": ETAPAS, "marca": MARCA}, ["nombre"]),
    _spec("actualizar_cliente", "MODIFICA un cliente. Obten el cliente_id con buscar_clientes.",
          {"cliente_id": N, "nombre": S, "email": S, "telefono": S, "pais": S, "idioma": S, "etapa": ETAPAS}, ["cliente_id"]),
    _spec("actualizar_tarea", "MODIFICA una tarea (completarla, cambiar prioridad, fecha, titulo o responsable). Obten el tarea_id con tareas_pendientes.",
          {"tarea_id": N, "estado": _E("pendiente", "en_curso", "bloqueada", "completada"), "prioridad": _E("baja", "media", "alta", "urgente"),
           "vence_en": S, "titulo": S, "asignado_a": S}, ["tarea_id"]),
    _spec("crear_reunion", "Registra una reunion con un cliente (inicio ISO 8601 con zona si se conoce).",
          {"cliente_id": N, "inicio": S, "duracion_min": N, "meet_url": S, "marca": MARCA}, ["cliente_id", "inicio"]),
    _spec("solicitar_aprobacion", "Crea una solicitud de aprobacion (publicacion, gasto, descuento, otro). Tu no puedes aprobarla.",
          {"tipo": _E("publicacion", "gasto", "descuento", "otro"), "descripcion": S}, ["tipo", "descripcion"]),
    _spec("confirmar_cambio", "La persona acaba de responder 'si' a los cambios que le mostraste: aplicarlos."),
    _spec("crear_contacto", "CREA un contacto (persona que no es cliente). Solo el nombre es obligatorio.",
          {"nombre": S, "tipo": _E("prospecto", "proveedor", "aliado", "agente_comercial", "equipo", "otro"), "email": S, "telefono": S, "empresa": S, "cargo": S, "pais": S, "idioma": S, "notas": S, "marca": MARCA}, ["nombre"]),
    _spec("actualizar_contacto", "MODIFICA un contacto. El contacto_id lo da buscar_contactos.",
          {"contacto_id": N, "nombre": S, "tipo": _E("prospecto", "proveedor", "aliado", "agente_comercial", "equipo", "otro"), "email": S, "telefono": S, "empresa": S, "cargo": S, "pais": S, "notas": S}, ["contacto_id"]),
    _spec("contacto_a_cliente", "Convierte un contacto en cliente (queda en los dos, enlazado).", {"contacto_id": N}, ["contacto_id"]),
    _spec("eliminar_propiedades", "BORRA propiedades por referencia (quedan ocultas, se puede deshacer).", {"referencias": {"type": "array", "items": S}}, ["referencias"]),
    _spec("deshacer_cambio", "Revierte el ultimo cambio hecho por esta persona."),
    _spec("guardar_preferencia", "Memoria permanente: como quiere la persona que respondas o un criterio a recordar ('siempre...', 'recuerda que...').", {"texto": S}, ["texto"]),
    _spec("olvidar_preferencia", "Deja de aplicar una preferencia guardada.", {"texto": S}, ["texto"]),
]
