#!/usr/bin/env bash
# Arma build/estudio: dependencias arm64 para el estudio (videos, posters, PDF) y la fuente Roboto.
set -euo pipefail
cd "$(dirname "$0")/.."
rm -rf build/estudio build/fuente
mkdir -p build/estudio build/fuente
python -m pip install --quiet --target build/estudio \
  --platform manylinux2014_aarch64 --python-version 3.12 --implementation cp --only-binary=:all: \
  -r lambda_estudio/requirements.txt
# font-roboto es Python puro y solo se publica como codigo fuente
python -m pip install --quiet --target build/fuente --no-deps font-roboto==0.0.1
cp -r build/fuente/font_roboto build/estudio/
cp lambda_estudio/estudio.py build/estudio/
find build/estudio -name "__pycache__" -type d -prune -exec rm -rf {} + 2>/dev/null || true
echo "estudio listo: $(du -sh build/estudio | cut -f1)"
