import os
import time
import threading
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor

import requests
from selenium import webdriver  # Chrome normal: no se oculta que es un programa
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import TimeoutException, WebDriverException

from . import config
from .recursos import version_chrome, ruta_opera
from .utils import log, sesion_muerta, parse_bdtab, parse_lista, origin_de
from .sitios import sin_login


def url_dia(origin, fecha_mdy):
    # sin sesion (Texas) DAYLIST manda a la portada; PREVIEW es la lista publica
    metodo = "PREVIEW" if sin_login(origin) else "DAYLIST"
    return f"{origin}/index.cfm?zaction=AUCTION&Zmethod={metodo}&AUCTIONDATE={fecha_mdy}"

# navegadores arrancan a la vez se pisan. Se crean de a uno.
_crear_lock = threading.Lock()

# Flags que le quitan a Chrome el freno de las ventanas que no estan a la vista
# (tapadas, minimizadas o en segundo plano). Sin esto el JS de la pagina se
# congela, las etiquetas no cargan y a los minutos la sesion se cae.
FLAGS_SIEMPRE_ACTIVO = (
    "--disable-backgrounding-occluded-windows",
    "--disable-background-timer-throttling",
    "--disable-renderer-backgrounding",
    "--disable-features=CalculateNativeWinOcclusion,IntensiveWakeUpThrottling",
)

# Se inyecta en cada pagina antes que su propio JS: el sitio siempre ve la
# pestana visible y con foco, asi no pausa sus cargas.
JS_SIEMPRE_VISIBLE = """
Object.defineProperty(document, 'hidden', {get: () => false, configurable: true});
Object.defineProperty(document, 'visibilityState', {get: () => 'visible', configurable: true});
Object.defineProperty(document, 'webkitHidden', {get: () => false, configurable: true});
document.hasFocus = () => true;
for (const ev of ['visibilitychange', 'webkitvisibilitychange', 'blur', 'pagehide', 'freeze']) {
  window.addEventListener(ev, e => e.stopImmediatePropagation(), true);
  document.addEventListener(ev, e => e.stopImmediatePropagation(), true);
}
"""


class Worker:
    """Un navegador propio. Procesa condados de a uno; varios Workers
    pueden correr en paralelo."""

    def __init__(self, nombre="nav", notificar=None, indice=0, control=None,
                 usuario=None, password=None):
        self.nombre = nombre
        self.usuario = usuario or config.USUARIO
        self.password = password or config.PASSWORD
        self.indice = indice
        self.notificar = notificar
        self.control = control
        self.condado = ""
        self.ev("abriendo navegador...")
        self.driver = self._abrir_driver()
        self.wait = WebDriverWait(self.driver, 20)
        self.ev("navegador listo")

    def ev(self, accion, chequear=True):
        """Reporta que esta haciendo este navegador (lo pinta el monitor de la GUI).

        Tambien es el punto de control: si la busqueda esta en pausa se queda
        esperando aca, y si se paro lanza Detenido."""
        if chequear and self.control:
            self.control.checkpoint()
        if self.notificar:
            try:
                self.notificar({"tipo": "nav", "nav": self.nombre,
                                "condado": self.condado, "accion": accion})
            except Exception:
                pass

    @staticmethod
    def _cerrar_opera_si_abierta():
        """Cierra Opera GX si esta corriendo (el perfil no se puede compartir)."""
        import subprocess
        try:
            result = subprocess.run(
                ["tasklist", "/FI", "IMAGENAME eq opera.exe", "/NH"],
                capture_output=True, text=True, timeout=5)
            if "opera.exe" in result.stdout.lower():
                log("  Cerrando Opera GX (el perfil no se puede compartir)...")
                subprocess.run(["taskkill", "/IM", "opera.exe", "/F"],
                               capture_output=True, timeout=10)
                time.sleep(2)
        except Exception:
            pass

    # ------------- ciclo de vida -------------
    def _abrir_driver(self):
        options = webdriver.ChromeOptions()
        options.page_load_strategy = "eager"
        options.add_experimental_option("prefs", {"profile.managed_default_content_settings.images": 2})
        for flag in ("--headless=new", "--user-agent=agencia-vigia/1.0", "--window-size=1200,900", "--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu"):
            options.add_argument(flag)
        drv = webdriver.Chrome(options=options)
        drv.set_page_load_timeout(config.PAGE_TIMEOUT)
        return drv

    def _recrear(self):
        try:
            self.driver.quit()
        except Exception:
            pass
        self.driver = self._abrir_driver()
        self.wait = WebDriverWait(self.driver, 20)

    def cerrar(self):
        try:
            self.driver.quit()
        except Exception:
            pass

    def get(self, url, intentos=2):
        """Navegacion anti-cuelgue: timeout + window.stop + recrear si el navegador muere."""
        for i in range(intentos):
            try:
                self.driver.get(url)
                return True
            except TimeoutException:
                try:
                    self.driver.execute_script("window.stop()")
                except Exception:
                    pass
                return True     # con 'eager' ya suele haber cargado lo necesario
            except WebDriverException as e:
                if sesion_muerta(e) and i < intentos - 1:
                    self._recrear()
                    continue
                raise
        return False

    # ------------- avisos / login -------------
    def aceptar_terminos(self):
        """Cierra BNOTACC y botones OK / I Agree / Continue (Bidder Training, etc.)."""
        d = self.driver
        for _ in range(8):
            b = [e for e in d.find_elements(By.ID, "BNOTACC") if e.is_displayed()]
            if b:
                try:
                    b[0].click()
                    time.sleep(2)
                    continue
                except Exception:
                    pass
            objetivo = None
            for c in d.find_elements(
                    By.XPATH, "//input[@type='button' or @type='submit']|//button|//a"):
                try:
                    if not c.is_displayed():
                        continue
                    txt = (c.get_attribute("value") or c.text or "").strip().lower()
                except Exception:
                    continue
                if txt in config.AFIRMATIVOS:
                    objetivo = c
                    break
            if objetivo:
                try:
                    objetivo.click()
                    time.sleep(2)
                    continue
                except Exception:
                    pass
            break

    def hay_form_login(self):
        return any(e.is_displayed() for e in self.driver.find_elements(By.ID, "LogName"))

    def login_en(self, origin):
        self.ev("iniciando sesion")
        self.get(f"{origin}/index.cfm?zaction=USER&zmethod=LOGIN")
        self.aceptar_terminos()
        try:
            u = WebDriverWait(self.driver, 15).until(
                EC.element_to_be_clickable((By.ID, "LogName")))
        except Exception:
            return not self.hay_form_login()
        p = self.driver.find_element(By.ID, "LogPass")
        u.clear()
        u.send_keys(self.usuario)
        p.clear()
        p.send_keys(self.password + Keys.RETURN)
        time.sleep(4)
        self.aceptar_terminos()
        return not self.hay_form_login()

    # ------------- calendario -------------
    def calendario_visible(self):
        return bool(self.driver.find_elements(
            By.CSS_SELECTOR, "div.CALMAIN, div.CALBOX[dayid]"))

    def en_mantenimiento(self):
        """El sitio del condado muestra 'Down for Maintenance' (pasa cada tanto)."""
        try:
            return "maintenance" in (self.driver.title or "").lower()
        except Exception:
            return False

    def ir_al_calendario(self, origin):
        """Entra por el boton Calendar (mas robusto que la URL), limpiando avisos/login."""
        self.ev("abriendo el sitio")
        if sin_login(origin):
            self.get(f"{origin}/index.cfm?ZACTION=USER&ZMETHOD=CALENDAR")
            if self.en_mantenimiento():
                self.ev("el sitio esta en mantenimiento")
                return False
            self.aceptar_terminos()
            try:
                WebDriverWait(self.driver, 20).until(lambda d: self.calendario_visible())
            except Exception:
                pass
            return self.calendario_visible()
        self.get(f"{origin}/index.cfm")
        if self.en_mantenimiento():
            self.ev("el sitio esta en mantenimiento")
            return False
        for _ in range(6):
            self.aceptar_terminos()
            if self.hay_form_login():
                self.login_en(origin)
                continue
            if self.calendario_visible():
                return True
            links = self.driver.find_elements(
                By.XPATH,
                "//div[contains(@class,'LN_MI')]//a[.//span[normalize-space(.)='Calendar']]")
            try:
                if links:
                    links[0].click()
                else:
                    self.get(f"{origin}/index.cfm?ZACTION=USER&ZMETHOD=CALENDAR")
            except Exception:
                self.get(f"{origin}/index.cfm?ZACTION=USER&ZMETHOD=CALENDAR")
            time.sleep(2)
        self.aceptar_terminos()
        return self.calendario_visible()

    def mes_actual_txt(self):
        els = self.driver.find_elements(By.CSS_SELECTOR, "div.CALDATE")
        return els[0].text.strip() if els else ""

    def primer_dia_futuro(self, desde):
        mejor = None
        for c in self.driver.find_elements(By.CSS_SELECTOR, "div.CALBOX[dayid]"):
            try:
                f = datetime.strptime(c.get_attribute("dayid"), "%m/%d/%Y").date()
            except Exception:
                continue
            if f >= desde and (mejor is None or f < mejor):
                mejor = f
        return mejor.strftime("%m/%d/%Y") if mejor else None

    def click_mes_siguiente(self):
        antes = self.mes_actual_txt()
        for a in self.driver.find_elements(By.CSS_SELECTOR, "div.CALNAV a"):
            t = a.text or ""
            if ">" in t and "<" not in t:               # link de mes siguiente
                try:
                    a.click()
                except Exception:
                    href = a.get_attribute("href")
                    if href:
                        self.get(href)
                time.sleep(2)
                self.aceptar_terminos()
                return self.mes_actual_txt() != antes
        return False

    def buscar_primer_dia(self, desde, max_meses=13):
        for _ in range(max_meses):
            mes = self.mes_actual_txt()
            self.ev(f"buscando subastas en {mes}" if mes else "leyendo calendario")
            dia = self.primer_dia_futuro(desde)
            if dia:
                return dia
            if not self.click_mes_siguiente():
                break
        return None

    # ------------- lista del dia -------------
    def _items_cargados(self, timeout):
        """Espera a que el dia pinte sus propiedades (en cualquier area)."""
        try:
            WebDriverWait(self.driver, timeout).until(
                EC.presence_of_element_located(
                    (By.CSS_SELECTOR, "div.Auct_Area div.AUCTION_ITEM td.AD_DTA")))
            return True
        except Exception:
            return False

    def esperar_dia(self, timeout=12, reintentar=True):
        """Espera a que cargue el dia. Si el encabezado o las propiedades no aparecen,
        recarga la pagina una vez antes de darlo por perdido (antes un dia lento se
        leia como 'sin activas' o cortaba el recorrido)."""
        try:
            WebDriverWait(self.driver, timeout).until(
                EC.presence_of_element_located(
                    (By.CSS_SELECTOR, "div.BLHeaderDateDisplay")))
        except Exception:
            if not reintentar:
                return False
            self.ev("el dia no cargo, recargando...")
            self.driver.refresh()
            self.aceptar_terminos()
            return self.esperar_dia(timeout, reintentar=False)
        if not self._items_cargados(15) and reintentar:
            self.ev("las propiedades no cargaron, recargando...")
            self.driver.refresh()
            self.aceptar_terminos()
            return self.esperar_dia(timeout, reintentar=False)
        time.sleep(1)
        return True

    def fecha_dia(self):
        txt = self.driver.find_element(
            By.CSS_SELECTOR, "div.BLHeaderDateDisplay").text.strip()
        try:
            return txt, datetime.strptime(txt, "%A %B %d, %Y")
        except Exception:
            return txt, None

    def _aids_en(self, area):
        """AIDs visibles ahora en un area (Area_R / Area_W)."""
        try:
            cont = self.driver.find_element(By.ID, area)
            return [a for a in (it.get_attribute("aid") for it in
                                cont.find_elements(By.CSS_SELECTOR, "div.AUCTION_ITEM")) if a]
        except Exception:
            return []

    def _total_paginas(self, letra):
        """Paginas del area segun el contador 'page X of N' (#maxWA / #maxWB)."""
        for id_ in (f"max{letra}A", f"max{letra}B"):
            try:
                txt = self.driver.find_element(By.ID, id_).get_attribute("textContent")
                return max(1, int(txt.strip()))
            except Exception:
                continue
        return 1

    def _pagina_siguiente(self, letra, timeout=15):
        """Clickea 'Next Page' del area y espera a que carguen OTRAS propiedades."""
        area = f"Area_{letra}"
        antes = set(self._aids_en(area))
        try:
            flecha = self.driver.find_element(
                By.CSS_SELECTOR, f"div.PageFrame[area='{letra}'] span.PageRight")
            self.driver.execute_script("arguments[0].click();", flecha)
        except Exception:
            return False
        fin = time.time() + timeout
        while time.time() < fin:
            ahora = set(self._aids_en(area))
            if ahora and ahora != antes:
                time.sleep(0.5)          # que termine de pintar la pagina
                return True
            time.sleep(0.3)
        return False

    def aids_activas(self, fecha_txt=""):
        """AIDs de propiedades ACTIVAS (Running + Waiting, TODAS las paginas).
        Omite Closed/Canceled."""
        aids = []
        origin = origin_de(self.driver.current_url)
        publico = sin_login(origin)
        if not hasattr(self, "_lista"):
            self._lista = {}

        def sumar(lista):
            for a in lista:
                if a not in aids:
                    aids.append(a)
            if publico:
                self._lista.update(parse_lista(self.driver.page_source, origin))

        sumar(self._aids_en("Area_R"))
        sumar(self._aids_en("Area_W"))

        paginas = self._total_paginas("W")
        for pag in range(2, paginas + 1):
            self.ev(f"{fecha_txt}: leyendo pagina {pag}/{paginas} ({len(aids)} hasta ahora)")
            if not self._pagina_siguiente("W"):
                log(f"    [{self.nombre}] {fecha_txt}: no cargo la pagina {pag}/{paginas}")
                break
            sumar(self._aids_en("Area_W"))
        return aids

    JS_CERRADAS = """
        const t = (e, c) => ((e.querySelector(c) || {}).textContent || '').trim();
        return Array.from(document.querySelectorAll('#Area_C div.AUCTION_ITEM')).map(e => [
            e.getAttribute('aid'), t(e, '.ASTAT_MSGA'), t(e, '.ASTAT_MSGB'),
            t(e, '.ASTAT_MSGD'), t(e, '.ASTAT_MSG_SOLDTO_MSG')]);
    """

    def estados_cerradas(self, fecha_txt=""):
        """{aid: (estado_texto, detalle)} de las subastas cerradas del dia, recorriendo
        todas sus paginas. estado_texto: 'Sold', 'Redeemed', 'Canceled ...'."""
        out = {}

        def leer():
            try:
                for aid, lbl, msg, monto, a_quien in self.driver.execute_script(
                        self.JS_CERRADAS) or []:
                    if not aid:
                        continue
                    if "sold" in lbl.lower():         # "Auction Sold": fecha, monto y comprador
                        out[aid] = ("Sold", f"Vendida en {monto} a {a_quien or '?'} ({msg})")
                    else:                             # "Auction Status": Redeemed / Canceled...
                        out[aid] = (msg, f"{msg} {monto}".strip())
            except Exception:
                pass

        leer()
        paginas = self._total_paginas("C")
        for pag in range(2, paginas + 1):
            self.ev(f"{fecha_txt}: cerradas pagina {pag}/{paginas}")
            if not self._pagina_siguiente("C"):
                break
            leer()
        return out

    def revisar_dia(self, origin, fecha_mdy):
        """Abre un dia puntual (mm/dd/yyyy) -> (activas, cerradas, fecha_txt, hora) o None."""
        self.get(url_dia(origin, fecha_mdy))
        self.aceptar_terminos()
        if not self.esperar_dia():
            return None
        fecha_txt, _ = self.fecha_dia()
        activas = self.aids_activas(fecha_txt)
        hora = self.hora_subasta()
        return activas, self.estados_cerradas(fecha_txt), fecha_txt, hora

    def actualizar_sitio(self, origin, estado, condado, fechas):
        """Revisa solo los dias pedidos (lista de date) de un condado.
        Devuelve {fecha_iso: (activas, cerradas)} ; None si no hubo acceso."""
        self.condado = condado
        if not self.ir_al_calendario(origin):
            self.ev("sitio en mantenimiento" if self.en_mantenimiento() else "SIN ACCESO")
            return None
        out = {}
        for i, f in enumerate(sorted(fechas), 1):
            self.ev(f"revisando {f:%m/%d/%Y} ({i}/{len(fechas)})")
            try:
                r = self.revisar_dia(origin, f.strftime("%m/%d/%Y"))
            except Exception as e:
                if sesion_muerta(e):
                    raise
                log(f"    [{self.nombre}] {condado} {f}: {e}")
                r = None
            out[f.isoformat()] = r
        self.ev(f"listo: {len(out)} dias revisados")
        return out

    def hora_subasta(self):
        for e in self.driver.find_elements(
                By.CSS_SELECTOR, "#Area_W .ASTAT_MSGB, #Area_R .ASTAT_MSGB"):
            t = (e.get_attribute("textContent") or "").strip()
            if t:
                return t
        return ""

    def link_siguiente(self):
        try:
            return self.driver.find_element(
                By.CSS_SELECTOR, "div.BLHeaderNext.BLArrow a").get_attribute("href")
        except Exception:
            return None

    # ------------- detalle -------------
    def scrapear_detalle_selenium(self, origin, aid, reintento=True):
        """Fallback: baja la ficha con el navegador (para las que bloquea requests)."""
        url = f"{origin}/index.cfm?zaction=auction&zmethod=details&AID={aid}&bypassPage=1"
        self.get(url)
        self.aceptar_terminos()
        try:
            WebDriverWait(self.driver, 15).until(
                EC.presence_of_element_located((By.CSS_SELECTOR, "table.bdTab")))
        except Exception:
            if reintento and not sin_login(origin) and self.hay_form_login():
                self.login_en(origin)
                return self.scrapear_detalle_selenium(origin, aid, reintento=False)
            raise
        res = parse_bdtab(self.driver.page_source, aid, url)
        return res or {"AID": aid, "URL": url}

    def sesion_requests(self):
        """Copia cookies + User-Agent del navegador logueado a una sesion requests."""
        s = requests.Session()
        for c in self.driver.get_cookies():
            s.cookies.set(c["name"], c["value"], domain=c.get("domain"))
        try:
            s.headers.update(
                {"User-Agent": self.driver.execute_script("return navigator.userAgent")})
        except Exception:
            pass
        return s

    def fetch_detalles(self, origin, tareas, workers=config.WORKERS_HTTP):
        """tareas = [(aid, meta_dict), ...] -> baja fichas en paralelo con requests."""
        if sin_login(origin):           # Texas: los datos ya se leyeron de la lista
            lista = getattr(self, "_lista", {})
            return [{**lista.get(aid, {"AID": aid}), "_ok": aid in lista, **meta}
                    for aid, meta in tareas]
        s = self.sesion_requests()

        def uno(t):
            aid, meta = t
            url = f"{origin}/index.cfm?zaction=auction&zmethod=details&AID={aid}&bypassPage=1"
            if self.control and self.control.detenido:
                return {"AID": aid, "URL": url, "_ok": False, **meta}
            try:
                r = s.get(url, timeout=25)
                res = parse_bdtab(r.text, aid, url)
                res = {**res, "_ok": True} if res else {"AID": aid, "URL": url, "_ok": False}
            except Exception as e:
                res = {"AID": aid, "URL": url, "_ok": False, "_err": str(e)}
            res.update(meta)
            return res

        with ThreadPoolExecutor(max_workers=workers) as ex:
            return list(ex.map(uno, tareas))

    # ------------- pipeline por sitio -------------
    def procesar_sitio(self, origin, estado, condado, desde, hasta=None, conocidos=None):
        """conocidos: AIDs que ya estan en la base -> no se les baja la ficha otra vez.
        En resumen["_vistos"] quedan TODAS las activas vistas y en resumen["_cerradas"]
        el estado de las cerradas de cada dia (para actualizar la base)."""
        conocidos = conocidos or set()
        resumen = {"Estado": estado, "Condado": condado, "Estatus": "", "Propiedades": 0,
                   "Nuevas": 0, "_vistos": {}, "_cerradas": {}}
        self.condado = condado

        if not self.ir_al_calendario(origin):
            resumen["Estatus"] = ("sitio en mantenimiento" if self.en_mantenimiento()
                                  else "sin acceso (login/aviso)")
            self.ev("SIN ACCESO")
            log(f"  [{self.nombre}] {condado}: sin acceso")
            return [], resumen

        dia = self.buscar_primer_dia(desde)
        if not dia:
            resumen["Estatus"] = "sin subastas disponibles"
            self.ev("sin subastas")
            log(f"  [{self.nombre}] {condado}: sin subastas")
            return [], resumen

        self.get(url_dia(origin, dia))
        self.aceptar_terminos()

        # FASE 1: juntar AIDs activos por dia
        dias, vistos = [], set()
        while True:
            if not self.esperar_dia():
                break
            fecha_txt, dt = self.fecha_dia()
            if fecha_txt in vistos:
                break
            vistos.add(fecha_txt)
            if dt and hasta and dt.date() > hasta:
                break
            if not (dt and dt.date() < desde):
                aids = self.aids_activas(fecha_txt)
                if conocidos:                       # solo si hay base: ver quien se cerro
                    resumen["_cerradas"].update(self.estados_cerradas(fecha_txt))
                if aids:
                    dias.append((fecha_txt, self.hora_subasta(), aids))
                    total = sum(len(x[2]) for x in dias)
                    self.ev(f"{fecha_txt}: +{len(aids)} activas ({total} acumuladas)")
                    log(f"    [{self.nombre}] {fecha_txt} -> {len(aids)} activas")
                else:
                    self.ev(f"{fecha_txt}: sin activas")
            href = self.link_siguiente()
            if not href:
                break
            self.get(href)
            self.aceptar_terminos()

        # FASE 2: fichas en paralelo con requests (solo las que no estan en la base)
        for f, h, aids in dias:
            for aid in aids:
                resumen["_vistos"][aid] = {"Fecha Subasta": f, "Hora Subasta": h}
        tareas = [(aid, {"Estado": estado, "Condado": condado,
                         "Fecha Subasta": f, "Hora Subasta": h})
                  for f, h, aids in dias for aid in aids if aid not in conocidos]
        ya = len(resumen["_vistos"]) - len(tareas)
        self.ev(f"bajando {len(tareas)} fichas nuevas" + (f" ({ya} ya estaban en la base)" if ya else "..."))
        filas = self.fetch_detalles(origin, tareas)

        fallidas = sum(1 for x in filas if not x.get("_ok"))
        if fallidas:
            self.ev(f"reintentando {fallidas} fichas con el navegador")
            log(f"    [{self.nombre}] requests fallo en {fallidas}/{len(filas)} -> navegador")
            for i, x in enumerate(filas):
                if not x.get("_ok"):
                    if self.control:
                        self.control.checkpoint()
                    try:
                        base = self.scrapear_detalle_selenium(origin, x["AID"])
                        base.update({"Estado": estado, "Condado": condado,
                                     "Fecha Subasta": x.get("Fecha Subasta", ""),
                                     "Hora Subasta": x.get("Hora Subasta", ""),
                                     "_ok": True})
                        filas[i] = base
                    except Exception as e:
                        log(f"      [{self.nombre}] ERROR aid {x['AID']}: {e}")

        filas = [x for x in filas if x.get("Case Number") or x.get("_ok")]
        if not dias:
            resumen["Estatus"] = "sin subastas disponibles"
        elif not filas:
            resumen["Estatus"] = "dias sin activas / fallo detalle"
        else:
            resumen["Estatus"] = "ok"
        if dias and resumen["_vistos"] and not tareas:
            resumen["Estatus"] = "ok"               # todas ya estaban en la base
        resumen["Nuevas"] = len(filas)
        resumen["Propiedades"] = len(resumen["_vistos"])
        self.ev(f"listo: {len(resumen['_vistos'])} activas ({len(filas)} nuevas)")
        log(f"  [{self.nombre}] {condado}: {resumen['Estatus']} ({len(filas)} props)")
        return filas, resumen
