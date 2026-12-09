"""Firma que se agrega SOLA a cada correo que sale (el modelo no la escribe).

Regla de marca: cada dominio firma con su marca y nunca menciona otra.
  - direccion@inversiones.example.com : la firma oficial de Directora (HTML e imagenes tomadas de un correo suyo ya enviado).
  - resto de Investment            : firma de equipo (logo, datos del buzon y aviso legal).
  - Associates y Construccion           : firmas de texto armadas con los datos de la base de conocimiento.
Para cambiar una firma: editar aqui (o reemplazar firmas/investment_ceo.html y sus imagenes) y desplegar.
"""
import base64
import html
from pathlib import Path

AQUI = Path(__file__).parent
# en el paquete de Lambda las imagenes van en firmas_datos/ para no chocar con este modulo
CARPETA = AQUI / "firmas_datos" if (AQUI / "firmas_datos").is_dir() else AQUI / "firmas"
DORADO, GRIS = "#C9A45C", "#8a8a8a"

AVISO_REGULADO = (
    "Este correo y sus anexos contienen información que puede ser confidencial, financiera, legal o de seguros, destinada exclusivamente a su destinatario. "
    "Su uso o divulgación indebida puede generar responsabilidad legal conforme a la Ley Gramm-Leach-Bliley y los Estatutos de Florida §§ 626.9651 y 688.004, "
    "según corresponda. Si lo recibió por error, notifique al remitente y elimínelo inmediatamente.",
    "This email and its attachments contain information that may be confidential, financial, legal, or insurance-related, intended solely for the designated recipient. "
    "Unauthorized use or disclosure may result in legal liability under the Gramm-Leach-Bliley Act and Florida Statutes §§ 626.9651 and 688.004, where applicable. "
    "If received in error, please notify the sender and delete it immediately.")
AVISO_SIMPLE = (
    "Este correo y sus anexos pueden contener información confidencial destinada exclusivamente a su destinatario. Si lo recibió por error, notifique al remitente y elimínelo.",
    "This email and its attachments may contain confidential information intended solely for the designated recipient. If received in error, please notify the sender and delete it.")

MARCAS = {
    "inversiones.example.com": {"nombre": "Marca Inversiones", "lema": "Construyendo Riqueza y Legados", "color": "#0a0a0a", "linea": DORADO,
                                    "web": "www.inversiones.example.com", "telefonos": ["+1 (555) 010-0001"], "aviso": AVISO_REGULADO, "remitente": "Marca Inversiones"},
    "servicios.example.com": {"nombre": "Marca Servicios", "lema": "Estructura para proteger. Estrategia para crecer. Visión para tu legado.", "color": "#0a0a0a",
                                    "linea": DORADO, "web": "www.servicios.example.com", "telefonos": ["+1 (555) 010-0001"], "aviso": AVISO_REGULADO,
                                    "remitente": "Marca Servicios"},
    "construccion.example.com": {"nombre": "Marca Construcción", "lema": "Del terreno a tu casa", "color": "#1a2744", "linea": "#c5a55a",
                                "web": "www.construccion.example.com", "telefonos": ["+1 (555) 010-0001 (español)", "+1 (555) 010-0002 (English)"], "aviso": AVISO_SIMPLE,
                                "remitente": "Marca Construcción"},
}


def _aviso(textos, linea):
    es, en = textos
    return (f'<table role="presentation" cellpadding="0" cellspacing="0" border="0" style="max-width:620px;margin-top:16px;"><tbody><tr>'
            f'<td style="border-top:1px solid {linea};padding-top:10px;font-family:Arial,Helvetica,sans-serif;font-size:9px;line-height:1.5;color:{GRIS};text-align:justify;">'
            f'<div style="font-weight:bold;margin-bottom:4px;">AVISO DE CONFIDENCIALIDAD</div><div style="margin-bottom:10px;">{es}</div>'
            f'<div style="font-weight:bold;margin-bottom:4px;">CONFIDENTIALITY NOTICE</div><div>{en}</div></td></tr></tbody></table>')


def _de_equipo(direccion, m, con_logo):
    datos = "".join(f"<div>{html.escape(t)}</div>" for t in m["telefonos"])
    datos += (f'<div><a href="mailto:{direccion}" style="color:#2b2b2b;text-decoration:none;">{direccion}</a></div>'
              f'<div><a href="https://{m["web"]}" style="color:#2b2b2b;text-decoration:none;">{m["web"]}</a></div>')
    logo = (f'<td style="vertical-align:middle;padding-right:18px;"><img src="cid:logo" width="130" alt="{html.escape(m["nombre"])}" style="display:block;border:0;"></td>'
            if con_logo else "")
    return (f'<table role="presentation" cellpadding="0" cellspacing="0" border="0" style="font-family:\'Century Gothic\',Arial,Helvetica,sans-serif;color:#2b2b2b;">'
            f'<tbody><tr>{logo}<td style="vertical-align:middle;border-left:2px solid {m["linea"]};padding-left:16px;font-size:12px;line-height:1.7;">'
            f'<div style="font-size:15px;font-weight:bold;color:{m["color"]};">{html.escape(m["nombre"])}</div>'
            f'<div style="color:{GRIS};margin-bottom:6px;">{html.escape(m["lema"])}</div>{datos}</td></tr></tbody></table>') + _aviso(m["aviso"], m["linea"])


def _imagen(nombre):
    return {"filename": nombre + ".png", "content": base64.b64encode((CARPETA / (nombre + ".png")).read_bytes()).decode("ascii"),
            "contentType": "image/png", "cid": nombre}


def componer(direccion, texto):
    """Devuelve (html, texto_plano, adjuntos_incrustados, nombre_remitente) para un correo desde `direccion`."""
    direccion = direccion.lower()
    usuario, dominio = direccion.split("@", 1)
    m = MARCAS.get(dominio)
    parrafos = "".join(f"<p>{html.escape(p).replace(chr(10), '<br>')}</p>" for p in texto.strip().split("\n\n"))
    cuerpo = f'<div style="font-family:Arial,Helvetica,sans-serif;font-size:14px;color:#2b2b2b;">{parrafos}</div>'
    if not m:
        return cuerpo, texto, [], None
    imagenes, remitente = [], m["remitente"]
    if direccion == "direccion@inversiones.example.com":
        firma = (CARPETA / "investment_ceo.html").read_text(encoding="utf-8")
        imagenes = [_imagen(n) for n in ("logo", "titulo", "tel", "email", "web", "instagram", "facebook")]
        remitente = "Directora General"
        pie_texto = ["Directora General", "CEO · Marca Inversiones"]
    else:
        con_logo = dominio == "inversiones.example.com"  # el logo lleva el nombre de Directora: nunca en Construccion
        firma = _de_equipo(direccion, m, con_logo)
        imagenes = [_imagen("logo")] if con_logo else []
        pie_texto = [m["nombre"]]
    plano = "\n".join([texto.strip(), "", "--", *pie_texto, *m["telefonos"], direccion, m["web"], "", m["aviso"][0], "", m["aviso"][1]])
    return f"{cuerpo}<div>--</div>{firma}", plano, imagenes, remitente
