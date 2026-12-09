"""Copia diaria de las dos bases a S3 (respaldos/AAAA-MM-DD/), en JSON comprimido.

Existe porque el plan gratuito de AWS solo deja 1 dia de copias automaticas de RDS. Aqui se guardan 30 dias (regla del bucket).
Es una copia LOGICA (filas y documentos), legible sin AWS. Despues de subir, la vuelve a leer y compara los conteos.
"""
import gzip
import json
import os
from datetime import datetime, timezone

import boto3
import psycopg
from bson import json_util
from psycopg import sql
from pymongo import MongoClient

REGION = os.environ["REGION"]
BUCKET = os.environ["ARCHIVOS_BUCKET"]
_sm = boto3.client("secretsmanager", region_name=REGION)
_s3 = boto3.client("s3", region_name=REGION)


def _secreto(arn):
    return json.loads(_sm.get_secret_value(SecretId=arn)["SecretString"])


def _guardar(clave, texto, esperado):
    _s3.put_object(Bucket=BUCKET, Key=clave, Body=gzip.compress(texto.encode("utf-8")), ContentType="application/json", ContentEncoding="gzip")
    leido = gzip.decompress(_s3.get_object(Bucket=BUCKET, Key=clave)["Body"].read()).decode("utf-8")
    n = len(json_util.loads(leido))
    if n != esperado:
        raise RuntimeError(f"{clave}: se guardaron {esperado} registros y se leen {n}")


def lambda_handler(_event, _ctx):
    dia = f"respaldos/{datetime.now(timezone.utc):%Y-%m-%d}"
    resumen = {"postgres": {}, "mongo": {}}

    s = _secreto(os.environ["PG_SECRET_ARN"])
    with psycopg.connect(host=s["host"], port=s["port"], dbname=s["dbname"], user=s["username"], password=s["password"], sslmode="require") as con:
        with con.cursor() as c:
            c.execute("select tablename from pg_tables where schemaname = 'public' and tablename <> '_migraciones' order by 1")
            for (tabla,) in c.fetchall():
                c.execute(sql.SQL("select coalesce(json_agg(t), '[]'::json)::text, count(*) from {} t").format(sql.Identifier(tabla)))
                texto, n = c.fetchone()
                _guardar(f"{dia}/postgres/{tabla}.json.gz", texto, n)
                resumen["postgres"][tabla] = n

    m = _secreto(os.environ["MONGO_SECRET_ARN"])
    db = MongoClient(m["uri"], serverSelectionTimeoutMS=8000)[m["dbname"]]
    for nombre in sorted(db.list_collection_names()):
        docs = list(db[nombre].find({}))
        _guardar(f"{dia}/mongo/{nombre}.json.gz", json_util.dumps(docs), len(docs))
        resumen["mongo"][nombre] = len(docs)

    total = {k: sum(v.values()) for k, v in resumen.items()}
    print(json.dumps({"respaldo": dia, "verificado": True, **total}))
    return {"carpeta": dia, "verificado": True, "registros": total, "detalle": resumen}
