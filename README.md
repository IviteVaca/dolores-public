# Dolores · agencia agéntica (versión demo)

> Versión pública y anonimizada del proyecto. Los nombres de las personas, las marcas, los correos, los teléfonos, las reglas internas del negocio y los datos de ejemplo se reemplazaron por valores genéricos ("Directora", "Revisor", "Marca Inversiones", "Marca Servicios", "Marca Construcción", dominios `example.com`).

Dolores es el agente principal de la agencia: un solo chat que concentra la información del negocio
(clientes, propiedades, reuniones, correos, CRM y Tax Deed) y responde "qué tenemos pendiente".

Todo el detalle está en [agencia-agentica/README.md](agencia-agentica/README.md).

| Carpeta | Qué hay |
|---|---|
| `agencia-agentica/terraform/` | Infraestructura en AWS (VPC, RDS PostgreSQL, MongoDB en EC2, Lambdas, API Gateway, Cognito, CloudFront) |
| `agencia-agentica/lambda_src/` | Código de los agentes (asistente, correo, CRM, cambios, marketing) |
| `agencia-agentica/frontend/` | Web del chat, CRM y Tax Deed |
| `agencia-agentica/scraper/` | Scraper de subastas Tax Deed (CodeBuild) |
| `agencia-agentica/db/` | Esquema y migraciones de PostgreSQL |
| `agencia-agentica/diagramas/` | Diagramas de arquitectura, datos, red y costos |
| `.github/workflows/` | Plan/Apply de Terraform (GitHub Actions está desactivado en este repositorio) |

Para desplegarlo en otra cuenta hay que cambiar el bucket del estado en `terraform/providers.tf` y los valores de `terraform/variables.tf`.

No hay claves en el repositorio: las contraseñas se generan con Terraform y viven en Secrets Manager / Parameter Store.
