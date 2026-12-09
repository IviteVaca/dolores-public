# ------------- Archivos de la agencia (documentos, imagenes, grabaciones) -------------
# La base de datos guarda solo el puntero (s3_key) y las etiquetas; el archivo vive aqui.
resource "aws_s3_bucket" "archivos" {
  bucket = "${local.name}-archivos-${random_id.suffix.hex}"
  tags   = merge(local.common_tags, { Name = "${local.name}-archivos" })

  lifecycle {
    prevent_destroy = true
  }
}

resource "aws_s3_bucket_public_access_block" "archivos" {
  # Seguro: si un fallo de red hace creer que el bucket no existe, Terraform se detiene en vez de quitar la proteccion.
  lifecycle {
    prevent_destroy = true
  }

  bucket                  = aws_s3_bucket.archivos.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_ownership_controls" "archivos" {
  bucket = aws_s3_bucket.archivos.id
  rule {
    object_ownership = "BucketOwnerEnforced"
  }
}

resource "aws_s3_bucket_versioning" "archivos" {
  # Seguro: si un fallo de red hace creer que el bucket no existe, Terraform se detiene en vez de quitar la proteccion.
  lifecycle {
    prevent_destroy = true
  }

  bucket = aws_s3_bucket.archivos.id
  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "archivos" {
  # Seguro: si un fallo de red hace creer que el bucket no existe, Terraform se detiene en vez de quitar la proteccion.
  lifecycle {
    prevent_destroy = true
  }

  bucket = aws_s3_bucket.archivos.id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
    bucket_key_enabled = true
  }
}

resource "aws_s3_bucket_lifecycle_configuration" "archivos" {
  # Seguro: si un fallo de red hace creer que el bucket no existe, Terraform se detiene en vez de quitar la proteccion.
  lifecycle {
    prevent_destroy = true
  }

  bucket = aws_s3_bucket.archivos.id

  rule {
    id     = "grabaciones-a-acceso-infrecuente"
    status = "Enabled"
    filter {
      prefix = "grabaciones/"
    }
    transition {
      days          = 30
      storage_class = "STANDARD_IA"
    }
    transition {
      days          = 365
      storage_class = "GLACIER_IR"
    }
  }

  rule {
    id     = "respaldos-30-dias"
    status = "Enabled"
    filter {
      prefix = "respaldos/"
    }
    expiration {
      days = 30
    }
  }

  rule {
    id     = "versiones-antiguas"
    status = "Enabled"
    filter {}
    noncurrent_version_expiration {
      noncurrent_days = 90
    }
    abort_incomplete_multipart_upload {
      days_after_initiation = 7
    }
  }

  depends_on = [aws_s3_bucket_versioning.archivos]
}

# Solo HTTPS
data "aws_iam_policy_document" "archivos" {
  statement {
    sid       = "SoloTLS"
    effect    = "Deny"
    actions   = ["s3:*"]
    resources = [aws_s3_bucket.archivos.arn, "${aws_s3_bucket.archivos.arn}/*"]
    principals {
      type        = "*"
      identifiers = ["*"]
    }
    condition {
      test     = "Bool"
      variable = "aws:SecureTransport"
      values   = ["false"]
    }
  }
}

resource "aws_s3_bucket_policy" "archivos" {
  # Seguro: si un fallo de red hace creer que el bucket no existe, Terraform se detiene en vez de quitar la proteccion.
  lifecycle {
    prevent_destroy = true
  }

  bucket     = aws_s3_bucket.archivos.id
  policy     = data.aws_iam_policy_document.archivos.json
  depends_on = [aws_s3_bucket_public_access_block.archivos]
}

# ------------- Front (pagina del asistente) -------------
resource "aws_s3_bucket" "front" {
  lifecycle {
    prevent_destroy = true
  }

  bucket        = "${local.name}-front-${random_id.suffix.hex}"
  force_destroy = true # solo contiene la pagina; se regenera desde el repo
  tags          = merge(local.common_tags, { Name = "${local.name}-front" })
}

resource "aws_s3_bucket_public_access_block" "front" {
  lifecycle {
    prevent_destroy = true
  }

  bucket                  = aws_s3_bucket.front.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_server_side_encryption_configuration" "front" {
  lifecycle {
    prevent_destroy = true
  }

  bucket = aws_s3_bucket.front.id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

resource "aws_s3_object" "index" {
  bucket        = aws_s3_bucket.front.id
  key           = "index.html"
  source        = "${path.module}/../frontend/index.html"
  etag          = filemd5("${path.module}/../frontend/index.html")
  content_type  = "text/html; charset=utf-8"
  cache_control = "no-cache"
}

# Librerias de la pagina (marked y DOMPurify) alojadas aqui para no depender de ningun CDN
resource "aws_s3_object" "vendor" {
  for_each      = fileset("${path.module}/../frontend/vendor", "*.js")
  bucket        = aws_s3_bucket.front.id
  key           = "vendor/${each.value}"
  source        = "${path.module}/../frontend/vendor/${each.value}"
  etag          = filemd5("${path.module}/../frontend/vendor/${each.value}")
  content_type  = "application/javascript; charset=utf-8"
  cache_control = "public, max-age=86400"
}

# Consola CRM (separada de la pagina del chat)
resource "aws_s3_object" "crm" {
  for_each      = { "crm.js" = "application/javascript; charset=utf-8", "crm.css" = "text/css; charset=utf-8", "taxdeed.js" = "application/javascript; charset=utf-8", "vendor/leaflet.css" = "text/css; charset=utf-8", "scraper.js" = "application/javascript; charset=utf-8", "scraper.css" = "text/css; charset=utf-8" }
  bucket        = aws_s3_bucket.front.id
  key           = each.key
  source        = "${path.module}/../frontend/${each.key}"
  etag          = filemd5("${path.module}/../frontend/${each.key}")
  content_type  = each.value
  cache_control = "no-cache"
}

# Configuracion que la pagina lee al cargar (sin secretos: URL de la API y datos publicos de Cognito)
resource "aws_s3_object" "config" {
  bucket = aws_s3_bucket.front.id
  key    = "config.json"
  content = jsonencode({
    api_url   = aws_apigatewayv2_api.main.api_endpoint
    client_id = aws_cognito_user_pool_client.web.id
    region    = var.aws_region
  })
  content_type  = "application/json"
  cache_control = "no-cache"
}
