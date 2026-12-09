"""Recomendacion de cuantos navegadores abrir segun la RAM y CPU del equipo."""
import os

from . import config

try:
    import psutil
except Exception:
    psutil = None


def _versiones_en(carpetas):
    versiones = []
    for c in carpetas:
        try:
            for nombre in os.listdir(c):
                partes = nombre.split(".")
                if len(partes) == 4 and all(p.isdigit() for p in partes):
                    versiones.append(int(partes[0]))
        except OSError:
            continue
    return versiones


def _carpetas_opera():
    local = os.environ.get("LOCALAPPDATA", "")
    return [os.path.join(local, r"Programs\Opera GX"),
            os.path.join(local, r"Programs\Opera")] if local else []


def ruta_opera():
    """Ruta al ejecutable de Opera GX (o Opera), o None."""
    for base in _carpetas_opera():
        exe = os.path.join(base, "opera.exe")
        if os.path.isfile(exe):
            return exe
    return None


def _chromium_de_opera():
    """Detecta la version de Chromium que Opera GX usa internamente.

    Opera GX usa un Chromium distinto a su propio numero de version
    (ej. Opera 140 → Chromium 157). Se busca en Local State del perfil.
    """
    import re
    local_state = os.path.join(
        os.environ.get("APPDATA", ""),
        r"Opera Software\Opera GX Stable\Local State")
    if os.path.isfile(local_state):
        try:
            with open(local_state, encoding="utf-8") as f:
                txt = f.read(500_000)
            for m in re.finditer(r'(\d{3}\.\d+\.\d+\.\d+)', txt):
                v = int(m.group(1).split(".")[0])
                if 100 < v < 300:
                    return v
        except Exception:
            pass
    return None


def version_chrome():
    """Version mayor del navegador (Chrome u Opera segun config). None si no se detecta."""
    if config.CHROME_VERSION:
        return config.CHROME_VERSION
    if getattr(config, "NAVEGADOR", "chrome") == "opera":
        v = _chromium_de_opera()
        if v:
            return v
        v = _versiones_en(_carpetas_opera())
        if v:
            return max(v)
    carpetas = [os.path.join(base, r"Google\Chrome\Application")
                for base in (os.environ.get("PROGRAMFILES", ""),
                             os.environ.get("PROGRAMFILES(X86)", ""),
                             os.environ.get("LOCALAPPDATA", "")) if base]
    v = _versiones_en(carpetas)
    return max(v) if v else None


def memoria_gb():
    """(total_gb, libre_gb) de la RAM del equipo."""
    if psutil:
        m = psutil.virtual_memory()
        return m.total / 2**30, m.available / 2**30
    try:                                            # Windows sin psutil
        import ctypes

        class MEM(ctypes.Structure):
            _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                        ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                        ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                        ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                        ("sullAvailExtendedVirtual", ctypes.c_ulonglong)]
        m = MEM()
        m.dwLength = ctypes.sizeof(MEM)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
        return m.ullTotalPhys / 2**30, m.ullAvailPhys / 2**30
    except Exception:
        return 0.0, 0.0


def recomendados():
    """(recomendado, total_gb, libre_gb).

    Cada navegador usa ~MB_POR_NAVEGADOR (medido: 3 navegadores ~1.4 GB).
    Se deja RESERVA_GB libre para Windows y el resto de programas, y no se
    pasa de la mitad de los nucleos para que no se trabe la CPU.
    """
    total, libre = memoria_gb()
    if total <= 0:
        return config.N_NAVEGADORES, total, libre
    por_ram = int((libre - config.RESERVA_GB) * 1024 // config.MB_POR_NAVEGADOR)
    por_cpu = max(1, (os.cpu_count() or 2) // 2)
    n = max(1, min(por_ram, por_cpu, config.MAX_NAVEGADORES))
    return n, total, libre
