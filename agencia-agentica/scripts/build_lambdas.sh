#!/usr/bin/env bash
# Arma build/pkg: dependencias para Lambda arm64 / Python 3.12 + los dos handlers + las migraciones SQL.
# Se ejecuta antes de terraform (el workflow lo hace solo). Funciona igual en Linux, macOS y Git Bash.
set -euo pipefail
cd "$(dirname "$0")/.."

rm -rf build/pkg
mkdir -p build/pkg/sql

# Ruedas precompiladas para Lambda (no para esta maquina)
python -m pip install --quiet --target build/pkg \
  --platform manylinux2014_aarch64 --python-version 3.12 --implementation cp --only-binary=:all: \
  -r lambda_src/requirements.txt

cp lambda_src/asistente.py lambda_src/db_admin.py lambda_src/crm.py lambda_src/correo.py lambda_src/cambios.py lambda_src/firmas.py lambda_src/respaldo.py lambda_src/marketing.py lambda_src/taxdeed.py build/pkg/
cp -r lambda_src/firmas build/pkg/firmas_datos
cp db/schema.sql build/pkg/sql/001_schema.sql
cp db/seed.sql   build/pkg/sql/002_seed.sql
# Migraciones nuevas: db/NNN_nombre.sql (NNN >= 003)
for f in db/[0-9][0-9][0-9]_*.sql; do [ -e "$f" ] && cp "$f" build/pkg/sql/; done

# Quita lo que no se usa en Lambda para acortar el arranque
find build/pkg -name "__pycache__" -type d -prune -exec rm -rf {} + 2>/dev/null || true
echo "paquete listo: $(du -sh build/pkg | cut -f1)"
