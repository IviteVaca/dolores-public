"""Una corrida del scraper en la nube (CodeBuild). Se prende, trabaja y se apaga.

Variables: ORIGEN (tx | fl), CONDADOS (separados por coma, solo fl), DIAS, REVISAR (si/no), CORRIDA (id),
BUCKET, IMPORTADOR (Lambda que carga a las bases), PERMITIR_FL, RA_USER y RA_PASS (Parameter Store).

El estado entre corridas es la base SQLite del scraper en s3://BUCKET/taxdeed/estado/taxdeed.db.
Florida solo corre si se habilita a proposito (hay que revisar antes los terminos del sitio) y hay clave cargada.
"""
import json
import os
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import boto3

BUCKET = os.environ["BUCKET"]
DATOS = Path("/tmp/td")
DATOS.mkdir(parents=True, exist_ok=True)
os.environ["TAXDEED_DATA_DIR"] = str(DATOS)
os.environ["TAXDEED_MAPA_CSV"] = str(Path(__file__).parent / "mapa_condados.csv")

from taxdeed import config, db, fema  # noqa: E402  (necesita las variables de arriba)

s3 = boto3.client("s3")
ESTADO = "taxdeed/estado/taxdeed.db"
CORRIDA = os.environ.get("CORRIDA") or datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
info = {"id": CORRIDA, "origen": os.environ.get("ORIGEN", "texas"), "estado": "corriendo", "inicio": datetime.now(timezone.utc).isoformat()}


def avance(paso, progreso, **extra):
    info.update(paso=paso, progreso=progreso, **extra)
    s3.put_object(Bucket=BUCKET, Key=f"taxdeed/corridas/{CORRIDA}.json", Body=json.dumps(info, ensure_ascii=False), ContentType="application/json")
    print(f"[{progreso:3d}%] {paso}", flush=True)


def cuenta():
    with db._con() as con:
        return {r[0]: r[1] for r in con.execute("select estatus, count(*) from propiedades group by estatus")}


def texas():
    from taxdeed.hctax import scrape_completo

    avance("Leyendo el listado de Harris County", 20)
    props = scrape_completo(con_detalles=False)
    if not props:
        raise RuntimeError("el sitio no devolvio propiedades (pudo cambiar o estar caido)")
    en_venta = [p for p in props if p.get("Estatus_sitio") == "For Sale"]
    for p in props:
        if p.get("Estatus_sitio") == "Cancelled":
            db.cambiar_estatus(p["Condado"], p["AID"], db.CANCELADA, detalle="Cancelled")
    nuevas, cambios = db.guardar_filas(en_venta, dominio="hctax.net")
    db.registrar_barrido("hctax", "TX", "Harris County Tax Sale", "", "", "ok", nuevas=nuevas, vistas=len(en_venta), cambios=cambios)
    return {"nuevas": nuevas, "cambios": cambios, "vistas": len(en_venta)}


def florida():
    if os.environ.get("PERMITIR_FL") != "si":
        raise RuntimeError("Florida esta desactivada: falta confirmar los terminos de RealAuction (variable scraper_florida)")
    if os.environ.get("RA_PASS", "PENDIENTE") in ("", "PENDIENTE"):
        raise RuntimeError("falta cargar el usuario y la clave de RealAuction en Parameter Store")
    config.USUARIO, config.PASSWORD = os.environ["RA_USER"], os.environ["RA_PASS"]
    from taxdeed.scraper import ejecutar, ejecutar_actualizacion, tareas_actualizacion
    from taxdeed.sitios import cargar_sitios

    quiero = {c.strip().lower() for c in os.environ.get("CONDADOS", "").split("|") if c.strip()}
    sitios = [s for s in cargar_sitios() if s["Estado"] == "FL" and (not quiero or s["Condado"].lower() in quiero)]
    if not sitios:
        raise RuntimeError("ningun condado coincide")
    hoy = date.today()
    if os.environ.get("REVISAR") == "si":  # primero los resultados de subastas que ya pasaron (ultimos 60 dias)
        pasadas = [x for x in db.subastas() if hoy - timedelta(days=60) <= date.fromisoformat(x["fecha_subasta"]) < hoy
                   and (not quiero or x["condado"].lower() in quiero)]
        if pasadas:
            avance(f"Revisando resultados de {len(pasadas)} subastas pasadas", 20)
            ejecutar_actualizacion(tareas_actualizacion(pasadas, cargar_sitios()), n_navegadores=1)
    avance(f"Buscando en {len(sitios)} condados de Florida", 40)
    filas, resumenes = ejecutar(sitios, hoy, hoy + timedelta(days=int(os.environ.get("DIAS", "90"))), n_navegadores=1, incremental=True)
    fallos = [r["Condado"] for r in resumenes if str(r.get("Estatus", "")).startswith(("fallo", "sin acceso"))]
    if fallos and len(fallos) == len(resumenes):
        raise RuntimeError("ningun condado se pudo leer (sin acceso o bloqueado). No se intenta saltar el bloqueo.")
    return {"nuevas": sum(r.get("Nuevas", 0) for r in resumenes), "cambios": sum(r.get("Cambios", 0) for r in resumenes), "vistas": len(filas), "sin_acceso": fallos}


def exportar():
    """Deja en S3 los archivos que lee el importador."""
    def subir(sql, nombre, transforma=dict):
        with db._con() as con:
            cuerpo = "\n".join(json.dumps(transforma(r), ensure_ascii=False, default=str) for r in con.execute(sql))
        s3.put_object(Bucket=BUCKET, Key=f"taxdeed/datos/{nombre}", Body=cuerpo.encode("utf-8"), ContentType="application/x-ndjson")

    def propiedad(r):
        d = dict(r)
        d["datos"] = json.loads(d.get("datos") or "{}")
        return d

    subir("select * from propiedades", "propiedades.jsonl", propiedad)
    subir("select * from historial", "historial.jsonl")
    subir("select * from barridos", "barridos.jsonl")


def ubicar(tope=300):
    """Coordenadas (Census) y zona de inundacion (FEMA) para lo nuevo que aun no las tiene."""
    try:
        geo = [json.loads(x) for x in s3.get_object(Bucket=BUCKET, Key="taxdeed/datos/geo.jsonl")["Body"].read().decode().splitlines()]
    except s3.exceptions.NoSuchKey:
        geo = []
    ya = {(g["condado"], g["aid"]) for g in geo if "lat" in g}
    with db._con() as con:
        faltan = con.execute("select condado, aid, datos from propiedades where estatus = 'Activa' and fecha_subasta >= date('now') order by primera_vez desc").fetchall()
    hechas = 0
    for r in faltan:
        if hechas >= tope:
            break
        clave = (r["condado"], str(r["aid"]))
        direccion = (json.loads(r["datos"] or "{}").get("Property Address") or "").strip()
        if clave in ya or not direccion[:1].isdigit():
            continue
        try:
            lugar = fema.geocodificar(direccion)
            if not lugar or lugar[2] != "census":  # las de Esri no se pueden guardar (su licencia)
                continue
            lon, lat, _, exacta = lugar
            registro = {"condado": clave[0], "aid": clave[1], "lon": lon, "lat": lat, "exacta": exacta}
            z = fema.zona_en(lon, lat)
            if z:
                registro.update(riesgo=fema.clasificar(z.get("FLD_ZONE"), z.get("ZONE_SUBTY")), zona_fema=z.get("FLD_ZONE"))
            geo = [g for g in geo if (g["condado"], g["aid"]) != clave] + [registro]
            hechas += 1
        except Exception as e:
            print("  sin ubicar:", direccion[:60], str(e)[:80])
    s3.put_object(Bucket=BUCKET, Key="taxdeed/datos/geo.jsonl", Body="\n".join(json.dumps(g) for g in geo).encode(), ContentType="application/x-ndjson")
    return hechas


def importar(prefijo):
    r = boto3.client("lambda", config=boto3.session.Config(read_timeout=200, retries={"max_attempts": 0})).invoke(
        FunctionName=os.environ["IMPORTADOR"], Payload=json.dumps({"accion": "importar_taxdeed", "prefijo": prefijo}).encode())
    salida = json.loads(r["Payload"].read())
    if r.get("FunctionError") or salida.get("error"):
        raise RuntimeError("no se pudo cargar a las bases: " + str(salida)[:200])
    return salida


def correr_fuente(modulo, solo=None):
    """Sitios que publican la lista: no necesitan navegador ni cuenta."""
    props, geo = modulo.leer(avance, solo) if solo else modulo.leer(avance)
    if not props:
        raise RuntimeError("la fuente no devolvio propiedades")
    avance("Ubicando en el mapa", 60)
    con_geo = {(g["condado"], g["aid"]) for g in geo}
    extra = 0
    for p in props:  # las que no traen coordenadas, por direccion con el geocodificador del Census (tope por corrida)
        direccion = p["datos"].get("Property Address") or ""
        if (p["condado"], p["aid"]) in con_geo or not direccion[:1].isdigit() or extra >= 200:
            continue
        extra += 1
        try:
            lugar = fema.geocodificar(direccion)
            if lugar and lugar[2] == "census":
                geo.append({"condado": p["condado"], "aid": p["aid"], "lon": lugar[0], "lat": lugar[1], "exacta": lugar[3]})
        except Exception as e:
            print("  sin ubicar:", str(e)[:80])
    ahora = datetime.now(timezone.utc).isoformat()
    for p in props:
        p.setdefault("primera_vez", ahora)
        p["ultima_vez"] = p["ultima_revision"] = ahora
    prefijo = f"taxdeed/fuentes/{modulo.CLAVE}/"
    for nombre, filas in (("propiedades.jsonl", props), ("geo.jsonl", geo)):
        s3.put_object(Bucket=BUCKET, Key=prefijo + nombre, Body="\n".join(json.dumps(x, ensure_ascii=False) for x in filas).encode("utf-8"))
    avance("Guardando en las bases de datos", 75)
    salida = importar(prefijo)
    return {"vistas": len(props), "nuevas": salida.get("nuevas", 0), "cambios": salida.get("cambios", 0)}


def correr_sqlite(leer_sitio):
    """Fuentes del programa original: guardan su estado en la base SQLite de S3."""
    s3.download_file(BUCKET, ESTADO, config.DB)
    db.iniciar()
    antes = cuenta()
    resultado = leer_sitio()
    db.marcar_pasadas()
    despues = cuenta()
    resultado.update(redimidas=despues.get("Redimida", 0) - antes.get("Redimida", 0), vendidas=despues.get("Vendida", 0) - antes.get("Vendida", 0))
    ubicar()
    exportar()
    s3.upload_file(config.DB, BUCKET, ESTADO)
    importar("taxdeed/datos/")
    return resultado


HARRIS = "Harris County Tax Sale"


def partes(estado, elegidos):
    """Las fuentes de un estado, segun los condados elegidos (vacio = todos)."""
    from fuentes import gwinnett, lgbs

    if estado == "texas":
        lista = []
        otros = elegidos - {HARRIS}
        if not elegidos or otros:
            lista.append(("resto de Texas", lambda: correr_fuente(lgbs, otros or None)))
        if not elegidos or HARRIS in elegidos:
            lista.append(("Harris County", lambda: correr_sqlite(texas)))
        return lista
    if estado == "georgia":
        return [("Gwinnett", lambda: correr_fuente(gwinnett))]
    if estado == "florida":
        return [("Florida", lambda: correr_sqlite(florida))]
    raise RuntimeError("estado no valido: " + estado)


def main():
    t = time.time()
    totales, fallos = {}, []
    elegidos = {c.strip() for c in os.environ.get("CONDADOS", "").split("|") if c.strip()}
    try:
        avance("Preparando", 5)
        lista = partes(info["origen"], elegidos)
        for nombre, correr in lista:
            try:
                for k, v in correr().items():
                    if isinstance(v, int):
                        totales[k] = totales.get(k, 0) + v
            except Exception as e:  # si una fuente falla, las demas siguen
                print(f"{nombre}: {e}")
                fallos.append(f"{nombre}: {str(e)[:150]}")
        if len(fallos) == len(lista):
            raise RuntimeError("; ".join(fallos))
        info.update(estado="listo", fin=datetime.now(timezone.utc).isoformat(), segundos=int(time.time() - t), fallos=fallos, **totales)
        avance("Listo", 100)
    except Exception as e:
        info.update(estado="error", error=str(e)[:300], fin=datetime.now(timezone.utc).isoformat())
        avance("No se completó", 100)
        sys.exit(1)


if __name__ == "__main__":
    main()
