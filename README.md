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

## Arquitectura

### Arquitectura en AWS

Los servicios que usa Dolores y cómo se conectan.

![Arquitectura en AWS](agencia-agentica/diagramas/1-arquitectura-aws-actual.png)

### Bases de datos en AWS

Dónde vive cada dato: PostgreSQL (RDS), MongoDB en EC2 y S3.

![Bases de datos en AWS](agencia-agentica/diagramas/2-arquitectura-aws-bases-de-datos.png)

### Motores y lenguajes

Qué guarda cada motor y con qué lenguaje se consulta.

![Motores y lenguajes](agencia-agentica/diagramas/3-bases-de-datos-motores-y-lenguajes.png)

### Red y seguridad

VPC, subredes públicas y privadas, NAT y grupos de seguridad.

![Red y seguridad](agencia-agentica/diagramas/4-red-vpc-y-seguridad.png)

### Costos reales

Cuánto cuesta cada pieza al mes.

![Costos reales](agencia-agentica/diagramas/5-costos-reales.png)

### Herramientas de Dolores

Las 56 herramientas del agente y su peso en tokens.

![Herramientas de Dolores](agencia-agentica/diagramas/6-herramientas-de-dolores.png)

Los archivos `.drawio` de cada diagrama están en [agencia-agentica/diagramas/](agencia-agentica/diagramas/) y se abren en https://app.diagrams.net.

No hay claves en el repositorio: las contraseñas se generan con Terraform y viven en Secrets Manager / Parameter Store.
