"""Aplica las migraciones SQL de la agencia sobre PostgreSQL.

- Corre como administrador (clave generada por RDS en Secrets Manager).
- Cada archivo sql/NNN_*.sql se aplica una sola vez; el registro vive en la tabla _migraciones.
- Despues crea o actualiza el usuario de la aplicacion y lo hace miembro de rol_asistente_interno.
- Es idempotente: se puede invocar las veces que haga falta.
"""
import json
import os
from pathlib import Path

import boto3
import psycopg
from psycopg import sql

REGION = os.environ["REGION"]
_sm = boto3.client("secretsmanager", region_name=REGION)


def _secreto(arn):
    return json.loads(_sm.get_secret_value(SecretId=arn)["SecretString"])


def _conectar(host, port, dbname, user, password):
    return psycopg.connect(
        host=host, port=port, dbname=dbname, user=user, password=password,
        sslmode="require", connect_timeout=10, autocommit=True,
    )


def lambda_handler(event, _ctx):
    maestro = _secreto(os.environ["MASTER_SECRET_ARN"])
    app = _secreto(os.environ["APP_SECRET_ARN"])
    aplicadas, omitidas = [], []

    with _conectar(app["host"], app["port"], app["dbname"], maestro["username"], maestro["password"]) as con:
        con.execute(
            "create table if not exists _migraciones ("
            "nombre text primary key, aplicada_en timestamptz not null default now())"
        )
        hechas = {r[0] for r in con.execute("select nombre from _migraciones")}

        # Base creada antes de existir el registro: no volver a correr el esquema.
        ya_tiene_esquema = con.execute("select to_regclass('public.marcas') is not null").fetchone()[0]

        for archivo in sorted(Path(__file__).parent.joinpath("sql").glob("[0-9][0-9][0-9]_*.sql")):
            if archivo.name in hechas:
                omitidas.append(archivo.name)
                continue
            if archivo.name == "001_schema.sql" and ya_tiene_esquema:
                con.execute("insert into _migraciones (nombre) values (%s)", (archivo.name,))
                omitidas.append(archivo.name + " (ya existia)")
                continue
            # Sin parametros, psycopg envia el texto completo (varias sentencias, begin/commit incluidos).
            con.execute(archivo.read_text(encoding="utf-8"))
            con.execute("insert into _migraciones (nombre) values (%s)", (archivo.name,))
            aplicadas.append(archivo.name)

        # Usuarios de aplicacion: el del asistente y el de la consola CRM (cada uno con su rol)
        for arn, rol in ((os.environ["APP_SECRET_ARN"], "rol_asistente_interno"), (os.environ["CRM_SECRET_ARN"], "rol_crm")):
            u = _secreto(arn)
            existe = con.execute("select 1 from pg_roles where rolname = %s", (u["username"],)).fetchone()
            verbo = "alter" if existe else "create"
            con.execute(sql.SQL(verbo + " role {} login password {}").format(sql.Identifier(u["username"]), sql.Literal(u["password"])))
            con.execute(sql.SQL("grant {} to {}").format(sql.Identifier(rol), sql.Identifier(u["username"])))
            con.execute(sql.SQL("grant connect on database {} to {}").format(sql.Identifier(u["dbname"]), sql.Identifier(u["username"])))

    resultado = {"aplicadas": aplicadas, "omitidas": omitidas, "usuarios_app": ["asistente", "crm"]}
    print(json.dumps(resultado))
    return resultado
