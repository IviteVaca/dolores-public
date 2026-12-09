"""Estudio de piezas: videos verticales animados (con voz de Amazon Polly), posters y PDF con los colores de cada marca.

No habla con las bases de datos: recibe todo en el evento y deja el resultado en s3://<bucket>/piezas/<id>/ junto con
estado.json. Metodos de video:
  texto     : tipografia cinetica (palabras que entran, subrayado, barra de progreso)
  ilustrado : iconos dibujados que aparecen y flotan, con subtitulos
Un proveedor externo de video con IA se agregaria como otro "estilo" (hoy no hay ninguno configurado).
"""
import io
import json
import math
import os
import subprocess
import time
import wave
from functools import lru_cache

import boto3
import imageio_ffmpeg
from font_roboto import Roboto, RobotoBold
from fpdf import FPDF
from PIL import Image, ImageDraw, ImageFont

REGION = os.environ.get("REGION", "us-east-1")
BUCKET = os.environ.get("BUCKET", "")
_s3 = boto3.client("s3", region_name=REGION)
_polly = boto3.client("polly", region_name=REGION)

MARCAS = {
    "investment": {"nombre": "Marca Inversiones", "fondo": (10, 10, 10), "fondo2": (38, 30, 12), "acento": (221, 178, 91),
                   "texto": (255, 255, 255), "suave": (207, 199, 182), "claro": (250, 248, 243), "oscuro": (10, 10, 10)},
    "associates": {"nombre": "Marca Servicios", "fondo": (10, 10, 10), "fondo2": (38, 30, 12), "acento": (221, 178, 91),
                   "texto": (255, 255, 255), "suave": (207, 199, 182), "claro": (250, 248, 243), "oscuro": (10, 10, 10)},
    "construccion": {"nombre": "Marca Construcción", "fondo": (26, 39, 68), "fondo2": (14, 22, 40), "acento": (197, 165, 90),
                "texto": (255, 255, 255), "suave": (200, 205, 218), "claro": (245, 240, 230), "oscuro": (26, 39, 68)},
}
VOCES = {"Lupe": "es-US", "Pedro": "es-US", "Mia": "es-MX", "Andres": "es-MX"}


@lru_cache(maxsize=64)
def fuente(tam, negrita=False):
    return ImageFont.truetype(RobotoBold if negrita else Roboto, tam)


def partir(texto, f, ancho):
    lineas, actual = [], ""
    for palabra in str(texto).split():
        prueba = (actual + " " + palabra).strip()
        if f.getlength(prueba) <= ancho or not actual:
            actual = prueba
        else:
            lineas.append(actual)
            actual = palabra
    if actual:
        lineas.append(actual)
    return lineas


def ajustar(texto, ancho, max_lineas, tam, minimo=22, negrita=True):
    while tam > minimo and len(partir(texto, fuente(tam, negrita), ancho)) > max_lineas:
        tam -= 3
    return fuente(tam, negrita), partir(texto, fuente(tam, negrita), ancho)[:max_lineas]


def suave(x):
    x = max(0.0, min(1.0, x))
    return 1 - (1 - x) ** 3


def mezcla(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def degradado(w, h, c1, c2):
    base = Image.new("RGB", (1, 64))
    for y in range(64):
        base.putpixel((0, y), mezcla(c1, c2, y / 63))
    return base.resize((w, h))


# ------------------------------------------------------------------ iconos (vectores propios, sin imagenes de terceros)
def icono(d, nombre, cx, cy, r, color, fondo):
    g = max(3, int(r * 0.09))
    E = lambda x0, y0, x1, y1, **k: d.ellipse([cx + x0 * r, cy + y0 * r, cx + x1 * r, cy + y1 * r], **k)
    R = lambda x0, y0, x1, y1, rad=0.08, **k: d.rounded_rectangle([cx + x0 * r, cy + y0 * r, cx + x1 * r, cy + y1 * r], radius=int(rad * r), **k)
    P = lambda *pts, **k: d.polygon([(cx + x * r, cy + y * r) for x, y in pts], **k)
    L = lambda *pts, ancho=1.6: d.line([(cx + x * r, cy + y * r) for x, y in pts], fill=color, width=int(g * ancho), joint="curve")
    if nombre == "escudo":
        P((0, -0.9), (0.75, -0.55), (0.65, 0.35), (0, 0.92), (-0.65, 0.35), (-0.75, -0.55), fill=color)
        d.line([(cx - 0.32 * r, cy + 0.02 * r), (cx - 0.06 * r, cy + 0.28 * r), (cx + 0.36 * r, cy - 0.24 * r)], fill=fondo, width=g * 2, joint="curve")
    elif nombre == "familia":
        for x, y, s in ((-0.46, -0.3, 0.24), (0.46, -0.3, 0.24), (0, 0.08, 0.17)):
            E(x - s, y - s, x + s, y + s, fill=color)
            R(x - s * 1.35, y + s * 1.15, x + s * 1.35, y + s * 4, rad=s * 1.1, fill=color)
    elif nombre == "casa":
        P((0, -0.82), (0.86, -0.08), (-0.86, -0.08), fill=color)
        R(-0.6, -0.12, 0.6, 0.76, fill=color)
        R(-0.17, 0.22, 0.17, 0.76, fill=fondo)
    elif nombre == "corazon":
        E(-0.76, -0.62, 0.02, 0.14, fill=color)
        E(-0.02, -0.62, 0.76, 0.14, fill=color)
        P((-0.72, -0.06), (0.72, -0.06), (0, 0.8), fill=color)
    elif nombre == "calendario":
        R(-0.72, -0.62, 0.72, 0.74, outline=color, width=g)
        R(-0.72, -0.62, 0.72, -0.26, fill=color)
        for i in range(3):
            for j in range(2):
                R(-0.5 + i * 0.4, -0.08 + j * 0.36, -0.3 + i * 0.4, 0.12 + j * 0.36, fill=color)
    elif nombre == "dinero":
        E(-0.8, -0.8, 0.8, 0.8, outline=color, width=g)
        f = fuente(int(r * 1.05), True)
        d.text((cx, cy), "$", font=f, fill=color, anchor="mm")
    elif nombre == "reloj":
        E(-0.8, -0.8, 0.8, 0.8, outline=color, width=g)
        L((0, -0.5), (0, 0), (0.36, 0.2))
    elif nombre == "telefono":
        R(-0.45, -0.85, 0.45, 0.85, rad=0.18, outline=color, width=g)
        E(-0.08, 0.6, 0.08, 0.76, fill=color)
        L((-0.18, -0.66), (0.18, -0.66), ancho=0.9)
    elif nombre == "documento":
        R(-0.58, -0.82, 0.58, 0.82, outline=color, width=g)
        for i in range(4):
            L((-0.34, -0.42 + i * 0.28), (0.34, -0.42 + i * 0.28), ancho=0.8)
    elif nombre == "check":
        E(-0.82, -0.82, 0.82, 0.82, fill=color)
        d.line([(cx - 0.4 * r, cy + 0.02 * r), (cx - 0.1 * r, cy + 0.32 * r), (cx + 0.44 * r, cy - 0.3 * r)], fill=fondo, width=g * 2, joint="curve")
    else:  # pregunta
        E(-0.82, -0.82, 0.82, 0.82, outline=color, width=g)
        d.text((cx, cy), "?", font=fuente(int(r * 1.15), True), fill=color, anchor="mm")


# ------------------------------------------------------------------ video
W, H, FPS = 720, 1280, 24


def voz(texto, nombre):
    if nombre not in VOCES:
        nombre = "Lupe"
    r = _polly.synthesize_speech(Engine="neural", VoiceId=nombre, LanguageCode=VOCES[nombre], OutputFormat="pcm", SampleRate="16000", Text=texto[:1500])
    return r["AudioStream"].read()


def trozos_subtitulo(texto, n=5):
    p = texto.split()
    partes = [p[i:i + n] for i in range(0, len(p), n)] or [[""]]
    if len(partes) > 1 and len(partes[-1]) < 3:  # evita subtitulos de una o dos palabras al final
        partes[-2:] = [partes[-2] + partes[-1]]
    return [" ".join(x) for x in partes]


def cuadro(estilo, m, escena, i, total, t, dur, avance, cta, aviso, base):
    im = base.copy()
    d = ImageDraw.Draw(im)
    oscuro = estilo == "texto" or i == total - 1
    color_t = m["texto"] if oscuro else m["oscuro"]
    fondo_medio = mezcla(m["fondo"], m["fondo2"], 0.4) if oscuro else m["claro"]
    entra = suave(t / 0.55)
    # circulos decorativos que se mueven despacio
    for k, (px, py, rr) in enumerate(((0.9, 0.12, 190), (0.05, 0.8, 240))):
        off = math.sin(t * 0.7 + k * 2 + i) * 22
        d.ellipse([px * W - rr + off, py * H - rr - off, px * W + rr + off, py * H + rr - off], outline=mezcla(fondo_medio, m["acento"], 0.28), width=4)
    d.text((48, 56), m["nombre"].upper(), font=fuente(24, True), fill=m["acento"])
    d.rounded_rectangle([48, 96, W - 48, 104], radius=4, fill=mezcla(fondo_medio, m["suave"], 0.35))
    d.rounded_rectangle([48, 96, 48 + max(8, int((W - 96) * avance)), 104], radius=4, fill=m["acento"])

    titulo = escena.get("titulo", "")
    if estilo == "ilustrado":
        flota = math.sin(t * 2.1) * 10
        r = int(150 * (0.55 + 0.45 * entra))
        d.ellipse([W / 2 - r * 1.45, 400 + flota - r * 1.45, W / 2 + r * 1.45, 400 + flota + r * 1.45], fill=mezcla(fondo_medio, m["acento"], 0.18))
        icono(d, escena.get("icono", "escudo"), W / 2, 400 + flota, r, m["acento"], fondo_medio)
        f, lineas = ajustar(titulo, W - 110, 3, 66)
        y = 660 + (1 - entra) * 60
        for linea in lineas:
            d.text((W / 2, y), linea, font=f, fill=color_t, anchor="ma")
            y += f.size * 1.18
    else:
        f, lineas = ajustar(titulo, W - 96, 4, 96)
        y, n = 300, 0
        for linea in lineas:
            x = 48
            for palabra in linea.split():
                p = suave((t - n * 0.13) / 0.35)
                if p > 0:
                    d.text((x, y + (1 - p) * 46), palabra, font=f, fill=mezcla(fondo_medio, color_t, p))
                x += f.getlength(palabra + " ")
                n += 1
            y += f.size * 1.14
        ancho = int(260 * suave((t - 0.5) / 0.7))
        if ancho:
            d.rounded_rectangle([48, y + 18, 48 + ancho, y + 32], radius=7, fill=m["acento"])
        if escena.get("texto"):
            fb, lb = ajustar(escena["texto"], W - 96, 3, 42, negrita=False)
            p = suave((t - 0.9) / 0.5)
            for k, linea in enumerate(lb):
                d.text((48, y + 78 + k * fb.size * 1.3), linea, font=fb, fill=mezcla(fondo_medio, m["suave"] if oscuro else m["oscuro"], p))
    # subtitulos de la narracion (se entiende sin audio)
    partes = trozos_subtitulo(escena.get("narracion", ""))
    actual = partes[min(len(partes) - 1, int(t / max(dur - 0.4, 0.1) * len(partes)))]
    fs, ls = ajustar(actual, W - 140, 2, 38)
    alto = len(ls) * fs.size * 1.28 + 30
    y0 = 960
    d.rounded_rectangle([46, y0, W - 46, y0 + alto], radius=22, fill=m["acento"])
    for k, linea in enumerate(ls):
        d.text((W / 2, y0 + 14 + k * fs.size * 1.28), linea, font=fs, fill=m["oscuro"], anchor="ma")
    if i == total - 1:
        if cta:
            fc, lc = ajustar(cta, W - 120, 2, 40)
            for k, linea in enumerate(lc):
                d.text((W / 2, 1110 + k * fc.size * 1.2), linea, font=fc, fill=m["acento"], anchor="ma")
        if aviso:
            fa = fuente(19)
            for k, linea in enumerate(partir(aviso, fa, W - 80)[:3]):
                d.text((W / 2, H - 76 + k * 22), linea, font=fa, fill=m["suave"], anchor="ma")
    return im


def video(pid, marca, spec):
    m = MARCAS.get(marca, MARCAS["investment"])
    estilo = "ilustrado" if spec.get("estilo") == "ilustrado" else "texto"
    escenas = spec["escenas"][:8]
    audios = [voz(e.get("narracion") or e.get("titulo", ""), spec.get("voz", "Lupe")) for e in escenas]
    pausa = bytes(int(16000 * 0.45) * 2)
    audios = [a + pausa for a in audios]
    duraciones = [len(a) / 32000 for a in audios]
    total = sum(duraciones)
    if total > 75:
        raise ValueError("el guion pasa de 75 segundos: acortalo")
    wav, mp4 = f"/tmp/{pid}.wav", f"/tmp/{pid}.mp4"
    with wave.open(wav, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(b"".join(audios))
    proc = subprocess.Popen(
        [imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
         "-i", wav, "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", "-shortest", mp4],
        stdin=subprocess.PIPE)
    hecho, portada = 0.0, None
    for i, (escena, dur) in enumerate(zip(escenas, duraciones)):
        ultimo = i == len(escenas) - 1
        base = degradado(W, H, m["fondo"], m["fondo2"]) if (estilo == "texto" or ultimo) else Image.new("RGB", (W, H), m["claro"])
        for n in range(int(round(dur * FPS))):
            t = n / FPS
            im = cuadro(estilo, m, escena, i, len(escenas), t, dur, (hecho + t) / total, spec.get("cta"), spec.get("aviso"), base)
            if portada is None and t > 1.4:
                portada = im
            proc.stdin.write(im.tobytes())
        hecho += dur
    proc.stdin.close()
    if proc.wait() != 0:
        raise RuntimeError("ffmpeg no pudo armar el video")
    buf = io.BytesIO()
    (portada or im).save(buf, "JPEG", quality=85)
    claves = [_subir(pid, "video.mp4", open(mp4, "rb").read(), "video/mp4"), _subir(pid, "portada.jpg", buf.getvalue(), "image/jpeg")]
    os.remove(wav)
    os.remove(mp4)
    caracteres = sum(len(e.get("narracion") or e.get("titulo", "")) for e in escenas)
    return claves, {"segundos": round(total, 1), "costo_usd": round(caracteres * 16 / 1e6, 4)}


# ------------------------------------------------------------------ posters
def poster(pid, marca, spec):
    m = MARCAS.get(marca, MARCAS["investment"])
    w, h = {"historia": (1080, 1920), "cuadrado": (1080, 1080)}.get(spec.get("formato"), (1080, 1350))
    diseno = spec.get("diseno") if spec.get("diseno") in ("impacto", "lista", "pregunta", "elegante") else "impacto"
    claro = diseno in ("lista", "elegante")
    fondo = m["claro"] if claro else m["fondo"]
    tinta = m["oscuro"] if claro else m["texto"]
    im = Image.new("RGB", (w, h), fondo) if claro else degradado(w, h, m["fondo"], m["fondo2"])
    d = ImageDraw.Draw(im)
    esc = h / 1350
    if diseno == "elegante":
        d.rectangle([34, 34, w - 34, h - 34], outline=m["acento"], width=4)
    if diseno == "lista":
        d.rectangle([0, 0, w, 22], fill=m["acento"])
    if diseno == "impacto":
        d.polygon([(w, 0), (w, h * 0.34), (w * 0.42, 0)], fill=mezcla(m["fondo"], m["acento"], 0.22))
    d.text((80, 80), m["nombre"].upper(), font=fuente(30, True), fill=mezcla(m["oscuro"], m["acento"], 0.7) if claro else m["acento"])
    y = int(190 * esc)
    if spec.get("antetitulo"):
        d.text((80, y), spec["antetitulo"].upper()[:60], font=fuente(34, True), fill=m["suave"] if not claro else (110, 100, 80))
        y += 66
    if diseno == "pregunta":
        icono(d, "pregunta", w - 150, 130, 72, m["acento"], m["fondo"])
    f, lineas = ajustar(spec.get("titular", ""), w - 160, 4, int(118 * min(esc, 1.15)), minimo=52)
    for linea in lineas:
        d.text((80, y), linea, font=f, fill=tinta)
        y += int(f.size * 1.1)
    d.rounded_rectangle([80, y + 16, 330, y + 32], radius=8, fill=m["acento"])
    y += 78
    if spec.get("subtitulo"):
        fs, ls = ajustar(spec["subtitulo"], w - 160, 3, 46, negrita=False)
        for linea in ls:
            d.text((80, y), linea, font=fs, fill=tinta)
            y += int(fs.size * 1.32)
        y += 26
    puntos = [p for p in spec.get("puntos", []) if p][:5]
    for p in puntos:
        icono(d, "check", 104, y + 28, 30, m["acento"], fondo)
        fp, lp = ajustar(p, w - 250, 2, 42, negrita=False)
        for linea in lp:
            d.text((158, y + 6), linea, font=fp, fill=tinta)
            y += int(fp.size * 1.3)
        y += 30
    if not puntos and spec.get("icono"):
        hueco = h - y - 330
        if hueco > 200:
            icono(d, spec["icono"], w / 2, y + hueco / 2, min(170, hueco / 2.4), m["acento"], fondo)
    base = h - 285
    if spec.get("cta"):
        fc, lc = ajustar(spec["cta"], w - 240, 1, 48)
        d.rounded_rectangle([80, base, w - 80, base + 106], radius=53, fill=m["acento"])
        d.text((w / 2, base + 53), lc[0], font=fc, fill=m["oscuro"], anchor="mm")
    if spec.get("contacto"):
        d.text((w / 2, base + 132), spec["contacto"][:80], font=fuente(32, True), fill=tinta, anchor="ma")
    if spec.get("aviso"):
        fa = fuente(22)
        for k, linea in enumerate(partir(spec["aviso"], fa, w - 160)[:3]):
            d.text((w / 2, h - 82 + k * 24), linea, font=fa, fill=(130, 122, 104), anchor="ma")
    png, pdf = io.BytesIO(), io.BytesIO()
    im.save(png, "PNG")
    im.save(pdf, "PDF", resolution=150)
    return [_subir(pid, "poster.png", png.getvalue(), "image/png"), _subir(pid, "poster.pdf", pdf.getvalue(), "application/pdf")], {"costo_usd": 0}


# ------------------------------------------------------------------ PDF de documentos (cotizaciones, listas de lotes...)
def pdf(pid, marca, spec):
    m = MARCAS.get(marca, MARCAS["investment"])
    doc = FPDF(format="letter")
    doc.add_font("R", "", Roboto)
    doc.add_font("R", "B", RobotoBold)
    doc.set_auto_page_break(True, margin=18)
    lineas = str(spec.get("contenido", "")).replace("\r", "").split("\n")
    ancha = any(l.count("|") > 6 for l in lineas)
    doc.add_page(orientation="L" if ancha else "P")
    doc.set_fill_color(*m["fondo"])
    doc.rect(0, 0, doc.w, 22, "F")
    doc.set_text_color(*m["acento"])
    doc.set_font("R", "B", 13)
    doc.set_xy(14, 7)
    doc.cell(0, 8, m["nombre"])
    doc.set_xy(14, 30)
    doc.set_text_color(20, 20, 20)
    doc.set_font("R", "B", 17)
    doc.multi_cell(0, 8, str(spec.get("titulo", "Documento")), new_x="LMARGIN", new_y="NEXT")
    doc.ln(2)
    tabla = []

    def volcar():
        if not tabla:
            return
        doc.set_font("R", "", 8.5 if len(tabla[0]) > 5 else 10)
        doc.set_fill_color(255, 255, 255)  # el relleno oscuro de la cabecera de pagina no debe pasar a las celdas
        doc.set_text_color(20, 20, 20)
        from fpdf.fonts import FontFace
        with doc.table(headings_style=FontFace(emphasis="BOLD", fill_color=m["acento"]), line_height=5.2, text_align="LEFT") as t:
            for fila in tabla:
                r = t.row()
                for celda in (fila + [""] * len(tabla[0]))[:len(tabla[0])]:
                    r.cell(celda)
        doc.ln(3)
        tabla.clear()

    for linea in lineas:
        s = linea.strip()
        if s.startswith("|"):
            celdas = [c.strip().replace("**", "") for c in s.strip("|").split("|")]
            if not all(set(c) <= set("-: ") for c in celdas):
                tabla.append(celdas)
            continue
        volcar()
        if not s:
            doc.ln(3)
            continue
        negrita = s.startswith("#")
        s = s.lstrip("# ").replace("**", "")
        if s.startswith(("- ", "* ")):
            s = "•  " + s[2:]
        doc.set_font("R", "B" if negrita else "", 13 if negrita else 11)
        doc.multi_cell(0, 6, s, new_x="LMARGIN", new_y="NEXT")
    volcar()
    if spec.get("aviso"):
        doc.ln(6)
        doc.set_font("R", "", 8)
        doc.set_text_color(120, 120, 120)
        doc.multi_cell(0, 4, spec["aviso"])
    return [_subir(pid, "documento.pdf", bytes(doc.output()), "application/pdf")], {"costo_usd": 0}


def _subir(pid, nombre, datos, tipo):
    clave = f"piezas/{pid}/{nombre}"
    _s3.put_object(Bucket=BUCKET, Key=clave, Body=datos, ContentType=tipo)
    return clave


def lambda_handler(event, _ctx):
    pid, tipo, inicio = event["id"], event["accion"], time.time()
    try:
        claves, extra = {"video": video, "poster": poster, "pdf": pdf}[tipo](pid, event.get("marca", "investment"), event["spec"])
        r = {"estado": "listo", "tipo": tipo, "archivos": claves, **extra}
        r["costo_usd"] = round(r.get("costo_usd", 0) + (time.time() - inicio) * 2 * 0.0000133, 4)
    except Exception as e:
        print("estudio:", repr(e))
        r = {"estado": "error", "tipo": tipo, "archivos": [], "detalle": str(e)[:300], "costo_usd": 0}
    r["tardo_s"] = round(time.time() - inicio, 1)
    _s3.put_object(Bucket=BUCKET, Key=f"piezas/{pid}/estado.json", Body=json.dumps(r), ContentType="application/json")
    return r
