import threading


class Detenido(Exception):
    """Se lanza en un punto de control cuando el usuario apreto Parar."""


class Control:
    """Pausar / reanudar / parar una busqueda desde otro hilo (la GUI).

    Los navegadores llaman a checkpoint() entre pasos: si esta en pausa se
    quedan esperando ahi; si se paro, lanza Detenido.
    """

    def __init__(self):
        self._corriendo = threading.Event()
        self._corriendo.set()
        self._parar = threading.Event()

    def pausar(self):
        self._corriendo.clear()

    def reanudar(self):
        self._corriendo.set()

    def parar(self):
        self._parar.set()
        self._corriendo.set()          # despierta a los que estaban en pausa

    @property
    def pausado(self):
        return not self._corriendo.is_set()

    @property
    def detenido(self):
        return self._parar.is_set()

    def checkpoint(self):
        while not self._corriendo.wait(0.3):
            if self._parar.is_set():
                break
        if self._parar.is_set():
            raise Detenido()
