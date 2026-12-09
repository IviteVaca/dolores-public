# Agencia agéntica: capa de datos y asistente interno

Todo vive en AWS (us-east-1), se despliega con Terraform (`terraform/`) y el workflow `.github/workflows/agencia-agentica.yml`.

## Qué hay

| Pieza | Para qué | Dónde |
|---|---|---|
| PostgreSQL 16 (RDS, privado, cifrado) | Datos relacionales: clientes, tareas, aprobaciones, propiedades, contratos | `db/`, `terraform/rds.tf` |
| MongoDB 9 + mongot en Docker (EC2, EBS cifrado, snapshots diarios) | Conocimiento, reuniones, detalle flexible de propiedades, búsqueda vectorial | `mongo/`, `terraform/mongo.tf` |
| S3 `archivos` (versionado, cifrado, solo HTTPS) | Documentos, imágenes, grabaciones; la base guarda solo el puntero | `terraform/s3.tf` |
| Lambda `asistente` + API Gateway + Cognito | El asistente de Directora y Revisor (Claude Haiku 4.5 con 10 herramientas fijas) | `lambda_src/asistente.py` |
| S3 `front` + CloudFront (HTTPS) | La página del asistente | `frontend/index.html` |
| Lambda `db-admin` | Aplica las migraciones SQL (una vez cada una) | `lambda_src/db_admin.py` |
| Alarmas, SNS, presupuesto | Errores del asistente, CPU y disco de Postgres, caída de la instancia de Mongo (se recupera sola) | `terraform/monitoring.tf` |

Diagramas: `modelo-datos.drawio` (bases de datos) y `arquitectura.drawio`.

## Cómo funciona el asistente
1. Directora o Revisor entran a la página (CloudFront) con correo y clave (Cognito, usuarios creados por el administrador, MFA opcional).
2. La página llama a `POST /asistente` con el token; API Gateway lo valida y limita a 5 peticiones por segundo.
3. La Lambda arma el contexto (últimos 10 mensajes desde Mongo) y llama a Claude con herramientas.
4. Claude solo puede pedir consultas **fijas y con parámetros**: nunca escribe SQL ni comandos de Mongo. Lectura: tareas, aprobaciones, reuniones, clientes, propiedades, documentos, conocimiento (búsqueda vectorial). Almacenamiento sin aprobación: crear tarea, guardar conocimiento. Archivos: enlace de descarga de 10 minutos con el nombre que se pida (el nombre interno en S3 no cambia).
5. Cada herramienta usada queda en la tabla `bitacora` (el usuario de la aplicación solo puede agregar, no editar ni borrar).
6. Publicar, gastar, dar descuentos o contactar clientes **no** es una herramienta: requiere aprobación de Directora.

## Dar de alta a Directora y a Revisor
```
terraform output crear_usuario        # plantilla del comando
```
Cambiar `CORREO` y la clave temporal. En el primer ingreso la página pide elegir una clave nueva.

## Migraciones de Postgres
Archivos `db/NNN_nombre.sql`. `001` y `002` salen de `schema.sql` y `seed.sql`. Para una migración nueva: crear `db/004_algo.sql`, hacer commit; el workflow reconstruye el paquete y la Lambda `db-admin` aplica solo las que faltan (registro en `_migraciones`).

## Poner en marcha desde cero
```
bash scripts/build_lambdas.sh      # arma build/pkg (dependencias arm64 para Lambda)
cd terraform && terraform init && terraform plan && terraform apply
```
La carpeta `build/` no se sube a Git (la regenera el script).

## Plan gratuito de AWS (importante)
La cuenta está en el plan gratuito, que limita lo que se puede crear. Por eso hoy:
- Mongo corre en `m7i-flex.large` (x86, 8 GB, elegible). Con plan de pago basta `mongo_instance_type = "t4g.large"` y `mongo_arch = "arm64"`: ~$15 al mes menos.
- Las copias automáticas de RDS son de 1 día (`rds_backup_days`); con plan de pago subir a 7 o más.
Al pasar a plan de pago no hay que rehacer nada: se cambian esas variables.

## Costo mensual estimado (sin verificar con la calculadora de AWS)
NAT ~$33 + tráfico, EC2 m7i-flex.large ~$70 (bajo plan de pago; en plan gratuito consume créditos) o t4g.large ~$49, RDS db.t4g.micro ~$13 + disco ~$3, CloudFront/API/Lambda/Cognito centavos para dos usuarios, Bedrock según uso (Haiku 4.5 es el modelo barato), Secrets Manager ~$2. El NAT es lo más caro para lo que hace: lo necesitan Mongo (bajar imágenes) y las Lambdas (Bedrock, Secrets Manager).

## Pendiente o a vigilar
- **Redis (Upstash):** necesita cuenta y URL; no se creó. El caché semántico ya tiene su colección y su índice vectorial en Mongo (`cache_respuestas`); falta conectarlo.
- **Telegram / WhatsApp:** cuando haya número, otra Lambda con el mismo `asistente.py` (los mensajes ya tienen canal).
- **Restauración:** probar una restauración antes de confiar en los respaldos (volumen desde snapshot; snapshot de RDS).
- **Borrado protegido:** instancia de Mongo (`disable_api_termination`), disco (`prevent_destroy`), bucket de archivos (`prevent_destroy`) y RDS (`deletion_protection`).
- **Cambiar la configuración de Mongo:** el `user_data` solo corre en el primer arranque; después editar `/opt/agencia-mongo` por SSM y `docker compose up -d`.
- **Presupuesto:** el filtro usa la etiqueta `Project`; hay que activarla como etiqueta de costos en Billing para que funcione. Se crea solo si se define `alert_email`.
- **mongot:** al actualizar de versión, probar que el índice se conserva.
- **TLS** entre mongod y mongot está desactivado: el tráfico no sale de la red interna de Docker.
