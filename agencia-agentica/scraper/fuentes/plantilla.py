"""ESQUELETO para sumar un condado con sitio propio. Copiar, completar y registrar en __init__.py.

Antes de escribirlo: revisar robots.txt y las condiciones del sitio; si prohibe la lectura automatica o pide cuenta
y no se tiene permiso, no se agrega.
"""
from .comun import bajar, numero  # noqa: F401

CLAVE, NOMBRE, ESTADO = "mi_condado", "Estado · Condado (sitio oficial)", "XX"
URL = "https://sitio-oficial-del-condado/lista"


def leer(avisar=print):
    """Devuelve (propiedades, geo) con el formato descrito en comun.py."""
    avisar("Leyendo la lista", 20)
    raise NotImplementedError("completar la lectura de " + URL)
