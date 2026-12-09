"""Registro de fuentes. Para sumar un condado: crear su modulo (ver plantilla.py) y agregarlo aqui."""
from . import gwinnett, lgbs

FUENTES = {m.CLAVE: m for m in (lgbs, gwinnett)}
