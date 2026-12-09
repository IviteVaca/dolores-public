#!/usr/bin/env bash
# Aplica Terraform SIN riesgo en una red inestable:
#   planea, y solo aplica si el plan no destruye nada (se permite reemplazar el disparador de migraciones).
# Con DNS caido Terraform puede creer que un recurso no existe y querer recrearlo: aqui se detiene.
set -uo pipefail
cd "$(dirname "$0")/../terraform"
for intento in 1 2 3 4 5 6 7 8; do
  if ! salida=$(terraform plan -input=false -no-color -out=tfplan 2>&1); then
    echo "plan $intento: $(echo "$salida" | grep -m1 '^Error' | cut -c1-110)"; sleep 12; continue
  fi
  peligro=$(echo "$salida" | grep -E "will be destroyed|must be replaced|BucketAlreadyExists" | grep -v "aws_lambda_invocation.migrar" || true)
  recrear_bucket=$(echo "$salida" | grep -E "# aws_s3_bucket\.(front|archivos) will be created|# aws_db_instance\.main will be created|# aws_instance\.mongo will be created" || true)
  if [ -n "$peligro$recrear_bucket" ]; then
    echo "DETENIDO: el plan destruye o recrea recursos que ya existen:"; echo "$peligro$recrear_bucket"; rm -f tfplan; exit 2
  fi
  echo "$salida" | grep -E "^Plan:|^No changes"
  res=$(terraform apply -input=false -no-color tfplan 2>&1)
  echo "$res" | grep -E "^Apply complete|^Error" | cut -c1-200
  if echo "$res" | grep -qE "^Apply complete|waiting for CloudFront"; then rm -f tfplan; exit 0; fi
  sleep 12
done
rm -f tfplan; echo "no se pudo aplicar tras varios intentos"; exit 1
