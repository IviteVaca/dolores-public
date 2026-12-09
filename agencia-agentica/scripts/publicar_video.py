"""Sube el proyecto de video a la nube (y, con --voz, carga las claves de ElevenLabs en Parameter Store).

Uso:  python scripts/publicar_video.py "C:/ruta/mi-video" [--voz]

Solo hace falta cuando cambia el proyecto de video. Quien usa Dolores no necesita este computador:
cada video se renderiza en AWS CodeBuild. Nunca se sube el .env ni se imprimen las claves.
"""
import io
import sys
import zipfile
from pathlib import Path

import boto3

NO = {"node_modules", "out", ".git", "build", "dist", "__pycache__"}

raiz = Path(sys.argv[1]).resolve()
if not (raiz / "package.json").exists():
    sys.exit("esa carpeta no es el proyecto de video")

memoria = io.BytesIO()
with zipfile.ZipFile(memoria, "w", zipfile.ZIP_DEFLATED) as z:
    for ruta in raiz.rglob("*"):
        partes = ruta.relative_to(raiz).parts
        if not ruta.is_file() or NO & set(partes) or ruta.name.startswith(".env") or partes[:2] == ("public", "dolores"):
            continue
        z.write(ruta, ruta.relative_to(raiz).as_posix())
s3 = boto3.client("s3", region_name="us-east-1")
# El bucket cambia con cada cuenta (lleva un sufijo al azar): se busca en la cuenta activa (AWS_PROFILE)
BUCKET = next(b["Name"] for b in s3.list_buckets()["Buckets"] if b["Name"].startswith("agencia-archivos-"))
s3.put_object(Bucket=BUCKET,Key="despliegue/video.zip", Body=memoria.getvalue())
print(f"proyecto publicado: {len(memoria.getvalue()) / 2**20:.1f} MB")

if "--voz" in sys.argv:
    valores = {}
    for linea in (raiz / ".env").read_text(encoding="utf-8-sig").splitlines():
        if "=" in linea and not linea.lstrip().startswith("#"):
            clave, valor = linea.split("=", 1)
            valores[clave.strip()] = valor.strip().strip('"').strip("'")
    valores.setdefault("ELEVENLABS_MODEL", "eleven_multilingual_v2")
    ssm = boto3.client("ssm", region_name="us-east-1")
    for clave in ("ELEVENLABS_API_KEY", "ELEVENLABS_VOICE_ID", "ELEVENLABS_MODEL"):
        if not valores.get(clave):
            sys.exit(f"falta {clave} en el .env")
        ssm.put_parameter(Name=f"/agencia/elevenlabs/{clave}", Value=valores[clave], Type="SecureString", Overwrite=True)
        print(f"{clave}: cargada (cifrada)")
