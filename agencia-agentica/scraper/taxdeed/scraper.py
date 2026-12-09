"""Reparte el trabajo entre N navegadores en paralelo y guarda todo en la base.

Dos modos:
  ejecutar()              busca subastas en los condados elegidos. Con incremental=True
                          (lo normal) solo baja la ficha de las propiedades nuevas; las que
                          ya estan en la base se marcan como vistas.
  ejecutar_actualizacion() revisa solo los dias guardados que se eligieron y detecta las que
                          se redimieron (pagaron), cancelaron, vendieron o ya no aparecen.
"""
import time
import queue
import threading
from datetime import date

from . import config, db
from .control import Control, Detenido
from .utils import log, origin_de, sesion_muerta
from .worker import Worker


def nombres_navegadores(cantidad_tareas, n_navegadores=None):
    """Nombres de los navegadores que se van a usar (nunca mas que tareas)."""
    n = max(1, min(n_navegadores or config.N_NAVEGADORES, cantidad_tareas))
    return [f"nav{i + 1}" for i in range(n)]


def _repartir(items, trabajo, notificar=None, control=None, n_navegadores=None,
              usuario=None, password=None, al_detener=None):
    """Motor comun: cola de items, N navegadores, Pausar/Parar, reintento si se cae
    un navegador. trabajo(worker, item) -> (filas, resumen)."""
    control = control or Control()
    nombres = nombres_navegadores(len(items), n_navegadores)
    cola = queue.Queue()
    for it in items:
        cola.put(it)

    todas, resumenes, navegadores, intentos = [], [], [], {}
    lock = threading.Lock()
    total, hechos = len(items), [0]

    def avisar(ev):
        if notificar:
            try:
                notificar(ev)
            except Exception:
                pass

    def registrar(filas, resumen):
        with lock:
            todas.extend(filas)
            resumenes.append(resumen)
            hechos[0] += 1
            n_hechos = hechos[0]
        avisar({"tipo": "condado", "filas": filas, "resumen": resumen})
        avisar({"tipo": "total", "hechos": n_hechos, "total": total})

    def trabajar(idx, nombre):
        fin = time.time() + idx * 3.0              # arranque escalonado, atento a Parar
        while time.time() < fin and not control.detenido:
            time.sleep(0.2)
        if control.detenido:
            return
        try:
            w = Worker(nombre, notificar=notificar, indice=idx, control=control,
                       usuario=usuario, password=password)
        except Detenido:
            return
        except Exception as e:
            avisar({"tipo": "nav", "nav": nombre, "condado": "",
                    "accion": f"no arranco: {str(e).splitlines()[0]}"})
            log(f"[{nombre}] no arranco: {e}")
            return                                  # sus items los toman los demas
        with lock:
            navegadores.append(w)

        while not control.detenido:
            try:
                control.checkpoint()                # si esta en pausa, espera aca
            except Detenido:
                break
            try:
                it = cola.get_nowait()
            except queue.Empty:
                break
            estado, condado = it["Estado"], it["Condado"]
            log(f"[{nombre}] ===== {estado} / {condado} =====")
            try:
                filas, resumen = trabajo(w, it)
                registrar(filas, resumen)
            except Detenido:
                w.condado = condado
                w.ev("detenido a mitad de condado", chequear=False)
                registrar([], {"Estado": estado, "Condado": condado,
                               "Estatus": "detenido (incompleto)", "Propiedades": 0})
                break
            except Exception as e:
                muerto = sesion_muerta(e)
                with lock:
                    intentos[condado] = intentos.get(condado, 0) + 1
                    reintentar = muerto and intentos[condado] < 2
                if muerto:
                    w.ev("navegador caido, reiniciando...", chequear=False)
                    log(f"  [{nombre}] {condado}: navegador caido, recreando...")
                    try:
                        w._recrear()
                    except Exception:
                        pass
                if reintentar:
                    cola.put(it)                    # lo reintenta este u otro navegador
                else:
                    w.ev("fallo", chequear=False)
                    log(f"  [{nombre}] {condado}: fallo -> {str(e).splitlines()[0]}")
                    registrar([], {"Estado": estado, "Condado": condado,
                                   "Estatus": "fallo", "Propiedades": 0})

        w.condado = ""
        w.ev("detenido" if control.detenido else "terminado", chequear=False)

    log(f"Lanzando {len(nombres)} navegadores...")
    avisar({"tipo": "total", "hechos": 0, "total": total})
    hilos = [threading.Thread(target=trabajar, args=(i, nombre), daemon=True)
             for i, nombre in enumerate(nombres)]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join()

    # items que nadie llego a procesar (se paro, o ningun navegador arranco)
    motivo = "no revisado (detenido)" if control.detenido else "fallo (sin navegador)"
    while True:
        try:
            it = cola.get_nowait()
        except queue.Empty:
            break
        registrar([], {"Estado": it["Estado"], "Condado": it["Condado"],
                       "Estatus": motivo, "Propiedades": 0})

    for w in navegadores:
        w.cerrar()
    return todas, resumenes


# ==================================================================== busqueda
def ejecutar(elegidos, desde, hasta, notificar=None, control=None, n_navegadores=None,
             usuario=None, password=None, incremental=True):
    """Busca subastas en los condados elegidos y las guarda en la base.

    incremental=True: las propiedades que ya estan en la base no se vuelven a bajar
    (solo se marcan como vistas y se actualiza su estado). Devuelve (filas, resumenes)
    con TODAS las activas vistas (nuevas + las que ya estaban).
    """
    db.iniciar()

    def trabajo(w, sitio):
        estado, condado = sitio["Estado"], sitio["Condado"]
        origin = origin_de(sitio["Dominio"])
        conocidos = db.aids_conocidos(condado) if incremental else set()
        filas, resumen = w.procesar_sitio(origin, estado, condado, desde, hasta,
                                          conocidos=conocidos)
        vistos = resumen.pop("_vistos", {})
        cerradas = resumen.pop("_cerradas", {})
        nuevas, cambios = db.guardar_filas(filas, dominio=origin)
        _, c2 = db.marcar_vistas(estado, condado, vistos)
        cambios += c2
        for aid, (txt, detalle) in cerradas.items():
            if aid in conocidos and db.cambiar_estatus(
                    condado, aid, db.estatus_de_texto(txt), detalle):
                cambios += 1
        resumen["Nuevas"], resumen["Cambios"] = nuevas, cambios
        db.registrar_barrido("incremental" if incremental else "completo", estado, condado,
                             desde, hasta, resumen["Estatus"], nuevas, len(vistos), cambios)
        # a la GUI van todas las activas de este condado (nuevas + guardadas)
        return db.cargar_aids(condado, vistos.keys()), resumen

    try:
        return _repartir(elegidos, trabajo, notificar, control, n_navegadores, usuario, password)
    finally:
        db.marcar_pasadas()


# ==================================================================== actualizaciones
def tareas_actualizacion(subastas_elegidas, sitios):
    """subastas_elegidas: filas de db.subastas() -> una tarea por condado con sus fechas."""
    dominios = {s["Condado"]: s["Dominio"] for s in sitios}
    por_condado = {}
    for s in subastas_elegidas:
        dom = s.get("dominio") or dominios.get(s["condado"], "")
        t = por_condado.setdefault(s["condado"], {"Estado": s["estado"], "Condado": s["condado"],
                                                  "Dominio": dom, "fechas": []})
        t["fechas"].append(date.fromisoformat(s["fecha_subasta"]))
    return [t for t in por_condado.values() if t["Dominio"]]


def ejecutar_actualizacion(tareas, notificar=None, control=None, n_navegadores=None,
                           usuario=None, password=None):
    """Revisa solo los dias elegidos y compara con la base.

    Por cada propiedad guardada de esos dias:
      sigue activa            -> Activa
      aparece como cerrada    -> Redimida / Cancelada / Vendida (con el texto del sitio)
      no esta en ningun lado  -> Ya no aparece
    Las activas nuevas que no estaban en la base se bajan y se agregan.
    Devuelve (filas, resumenes): filas = propiedades de esos dias con su estado nuevo.
    """
    db.iniciar()

    def trabajo(w, t):
        estado, condado = t["Estado"], t["Condado"]
        origin = origin_de(t["Dominio"])
        resumen = {"Estado": estado, "Condado": condado, "Estatus": "", "Propiedades": 0,
                   "Siguen": 0, "Redimidas": 0, "Canceladas": 0, "Vendidas": 0,
                   "No aparecen": 0, "Nuevas": 0, "Cambios": 0}
        dias = w.actualizar_sitio(origin, estado, condado, t["fechas"])
        if dias is None:
            resumen["Estatus"] = ("sitio en mantenimiento" if w.en_mantenimiento()
                                  else "sin acceso (login/aviso)")
            return [], resumen
        aids_tocados, nuevas_tareas = set(), []
        for fecha_iso, r in dias.items():
            guardadas = db.aids_por_fecha(condado, fecha_iso)
            if r is None:                            # el dia no cargo: no se toca nada
                aids_tocados.update(guardadas)
                continue
            activas, cerradas, fecha_txt, hora = r
            activas = set(activas)
            for aid in guardadas:
                aids_tocados.add(aid)
                if aid in activas:
                    nuevo, detalle = db.ACTIVA, ""
                    resumen["Siguen"] += 1
                elif aid in cerradas:
                    txt, detalle = cerradas[aid]
                    nuevo = db.estatus_de_texto(txt)
                    clave = {db.REDIMIDA: "Redimidas", db.CANCELADA: "Canceladas",
                             db.VENDIDA: "Vendidas"}.get(nuevo, "Canceladas")
                    resumen[clave] += 1
                else:
                    nuevo, detalle = db.NO_APARECE, ""
                    resumen["No aparecen"] += 1
                if db.cambiar_estatus(condado, aid, nuevo, detalle):
                    resumen["Cambios"] += 1
            conocidos = db.aids_conocidos(condado)
            for aid in activas - conocidos:          # aparecio algo nuevo ese dia
                nuevas_tareas.append((aid, {"Estado": estado, "Condado": condado,
                                            "Fecha Subasta": fecha_txt, "Hora Subasta": hora}))
                aids_tocados.add(aid)
        if nuevas_tareas:
            w.ev(f"bajando {len(nuevas_tareas)} fichas nuevas...")
            filas = [f for f in w.fetch_detalles(origin, nuevas_tareas) if f.get("_ok")]
            resumen["Nuevas"], _ = db.guardar_filas(filas, dominio=origin)
        resumen["Estatus"] = "ok"
        resumen["Propiedades"] = len(aids_tocados)
        db.registrar_barrido("actualizacion", estado, condado, min(t["fechas"]),
                             max(t["fechas"]), "ok", resumen["Nuevas"], resumen["Siguen"],
                             resumen["Cambios"])
        w.ev(f"listo: {resumen['Siguen']} siguen, {resumen['Redimidas']} redimidas, "
             f"{resumen['Canceladas']} canceladas, {resumen['No aparecen']} no aparecen",
             chequear=False)
        return db.cargar_aids(condado, aids_tocados), resumen

    return _repartir(tareas, trabajo, notificar, control, n_navegadores, usuario, password)
