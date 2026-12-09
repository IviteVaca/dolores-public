# Un solo paquete (dependencias compartidas) para las dos Lambdas. Lo arma scripts/build_lambdas.sh
# (el workflow y el uso local lo ejecutan antes de terraform) en build/pkg.
data "archive_file" "lambdas" {
  type        = "zip"
  source_dir  = "${path.module}/../build/pkg"
  output_path = "${path.module}/../build/agencia-lambdas.zip"
}

data "aws_caller_identity" "current" {}

data "aws_iam_policy_document" "lambda_assume" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["lambda.amazonaws.com"]
    }
  }
}

# ================= Asistente (Claude + herramientas de solo lectura/almacenamiento) =================
resource "aws_iam_role" "asistente" {
  name               = "${local.name}-asistente"
  assume_role_policy = data.aws_iam_policy_document.lambda_assume.json
  tags               = local.common_tags
}

resource "aws_iam_role_policy_attachment" "asistente_vpc" {
  role       = aws_iam_role.asistente.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaVPCAccessExecutionRole"
}

data "aws_iam_policy_document" "asistente" {
  statement {
    sid       = "LeerSecretosDeLasBases"
    actions   = ["secretsmanager:GetSecretValue"]
    resources = [aws_secretsmanager_secret.pg_app.arn, aws_secretsmanager_secret.mongo.arn]
  }

  # Claude por perfil de inferencia (el perfil global enruta a cualquier region) y Titan para embeddings.
  statement {
    sid     = "Bedrock"
    actions = ["bedrock:InvokeModel", "bedrock:Converse"]
    resources = [
      "arn:aws:bedrock:*::foundation-model/anthropic.claude-*",
      "arn:aws:bedrock:${var.aws_region}:${data.aws_caller_identity.current.account_id}:inference-profile/${var.bedrock_model_id}",
      "arn:aws:bedrock:${var.aws_region}:${data.aws_caller_identity.current.account_id}:inference-profile/${var.fallback_model_id}",
      "arn:aws:bedrock:${var.aws_region}::foundation-model/${var.embedding_model_id}",
    ]
  }

  # Entregar archivos: solo lectura del bucket de archivos (URL firmada de corta duracion)
  statement {
    sid       = "LeerArchivos"
    actions   = ["s3:GetObject", "s3:ListBucket"]
    resources = [aws_s3_bucket.archivos.arn, "${aws_s3_bucket.archivos.arn}/*"]
  }

  # Tokens de correo (solo lectura, solo estos tres parametros)
  statement {
    sid       = "LeerTokensDeCorreo"
    actions   = ["ssm:GetParameters"]
    resources = [for p in aws_ssm_parameter.correo : p.arn]
  }

  # Videos: dejar el guion en la cola que atiende el computador y marcar la pieza como "en cola"
  statement {
    sid       = "EncolarVideos"
    actions   = ["s3:PutObject"]
    resources = ["${aws_s3_bucket.archivos.arn}/trabajos-video/pendiente/*", "${aws_s3_bucket.archivos.arn}/piezas/*/estado.json"]
  }

  statement {
    sid       = "PrenderElEquipoDeVideo"
    actions   = ["codebuild:StartBuild"]
    resources = [aws_codebuild_project.video.arn]
  }

  statement {
    sid       = "PrenderElScraper"
    actions   = ["codebuild:StartBuild"]
    resources = ["arn:aws:codebuild:${var.aws_region}:${data.aws_caller_identity.current.account_id}:project/${local.name}-scraper"]
  }

  statement {
    sid       = "EstadoDeLasCorridas"
    actions   = ["s3:PutObject", "s3:DeleteObject"]
    resources = ["${aws_s3_bucket.archivos.arn}/taxdeed/corridas/*"]
  }

  statement {
    sid       = "UsarElEstudio"
    actions   = ["lambda:InvokeFunction"]
    resources = [aws_lambda_function.estudio.arn]
  }

  # Adjuntos del chat y del correo (chat/) y documentos guardados a pedido (documentos/). No puede borrar.
  statement {
    sid       = "GuardarAdjuntosDelChat"
    actions   = ["s3:PutObject"]
    resources = ["${aws_s3_bucket.archivos.arn}/chat/*", "${aws_s3_bucket.archivos.arn}/documentos/*"]
  }
}

resource "aws_iam_role_policy" "asistente" {
  name   = "${local.name}-asistente"
  role   = aws_iam_role.asistente.id
  policy = data.aws_iam_policy_document.asistente.json
}

resource "aws_cloudwatch_log_group" "asistente" {
  name              = "/aws/lambda/${local.name}-asistente"
  retention_in_days = 14
  tags              = local.common_tags
}

resource "aws_lambda_function" "asistente" {
  function_name    = "${local.name}-asistente"
  description      = "Asistente interno (Claude sobre Postgres y Mongo)"
  role             = aws_iam_role.asistente.arn
  handler          = "asistente.lambda_handler"
  runtime          = "python3.12"
  architectures    = ["arm64"]
  timeout          = 180 # las tareas automaticas (vigilar, proponer) tardan mas que un mensaje
  memory_size      = 512
  filename         = data.archive_file.lambdas.output_path
  source_code_hash = data.archive_file.lambdas.output_base64sha256

  vpc_config {
    subnet_ids         = aws_subnet.private[*].id
    security_group_ids = [aws_security_group.agentes.id]
  }

  environment {
    variables = {
      PG_SECRET_ARN     = aws_secretsmanager_secret.pg_app.arn
      MONGO_SECRET_ARN  = aws_secretsmanager_secret.mongo.arn
      MODEL_ID          = var.bedrock_model_id
      FALLBACK_MODEL_ID = var.fallback_model_id
      EMBED_MODEL_ID    = var.embedding_model_id
      ARCHIVOS_BUCKET   = aws_s3_bucket.archivos.bucket
      CORREO_PREFIJO    = "/${local.name}/hostinger"
      ESTUDIO_FUNCTION  = aws_lambda_function.estudio.function_name
      ESTUDIO_TOPE_USD  = "10"
      VIDEO_PROJECT     = aws_codebuild_project.video.name
      SCRAPER_PROJECT   = "${local.name}-scraper"
      REGION            = var.aws_region
    }
  }

  depends_on = [
    aws_cloudwatch_log_group.asistente,
    aws_iam_role_policy.asistente,
    aws_iam_role_policy_attachment.asistente_vpc,
    aws_lambda_invocation.migrar,
  ]

  tags = local.common_tags
}

# ================= db-admin: aplica las migraciones SQL (una sola vez cada una) =================
resource "aws_iam_role" "db_admin" {
  name               = "${local.name}-db-admin"
  assume_role_policy = data.aws_iam_policy_document.lambda_assume.json
  tags               = local.common_tags
}

resource "aws_iam_role_policy_attachment" "db_admin_vpc" {
  role       = aws_iam_role.db_admin.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaVPCAccessExecutionRole"
}

data "aws_iam_policy_document" "db_admin" {
  statement {
    sid     = "LeerClavesDePostgres"
    actions = ["secretsmanager:GetSecretValue"]
    resources = [
      aws_secretsmanager_secret.pg_app.arn,
      aws_secretsmanager_secret.pg_crm.arn,
      aws_db_instance.main.master_user_secret[0].secret_arn,
    ]
  }
}

resource "aws_iam_role_policy" "db_admin" {
  name   = "${local.name}-db-admin"
  role   = aws_iam_role.db_admin.id
  policy = data.aws_iam_policy_document.db_admin.json
}

resource "aws_cloudwatch_log_group" "db_admin" {
  name              = "/aws/lambda/${local.name}-db-admin"
  retention_in_days = 14
  tags              = local.common_tags
}

resource "aws_lambda_function" "db_admin" {
  function_name    = "${local.name}-db-admin"
  description      = "Migraciones de PostgreSQL (invocada por Terraform; no tiene URL ni ruta publica)"
  role             = aws_iam_role.db_admin.arn
  handler          = "db_admin.lambda_handler"
  runtime          = "python3.12"
  architectures    = ["arm64"]
  timeout          = 120
  memory_size      = 256
  filename         = data.archive_file.lambdas.output_path
  source_code_hash = data.archive_file.lambdas.output_base64sha256

  vpc_config {
    subnet_ids         = aws_subnet.private[*].id
    security_group_ids = [aws_security_group.agentes.id]
  }

  environment {
    variables = {
      MASTER_SECRET_ARN = aws_db_instance.main.master_user_secret[0].secret_arn
      APP_SECRET_ARN    = aws_secretsmanager_secret.pg_app.arn
      CRM_SECRET_ARN    = aws_secretsmanager_secret.pg_crm.arn
      REGION            = var.aws_region
    }
  }

  depends_on = [
    aws_cloudwatch_log_group.db_admin,
    aws_iam_role_policy.db_admin,
    aws_iam_role_policy_attachment.db_admin_vpc,
    aws_secretsmanager_secret_version.pg_app,
    aws_secretsmanager_secret_version.pg_crm,
  ]

  tags = local.common_tags
}

# Corre las migraciones pendientes en cada apply que cambie el paquete (es idempotente: lleva registro en _migraciones).
resource "aws_lambda_invocation" "migrar" {
  function_name = aws_lambda_function.db_admin.function_name
  input         = jsonencode({ accion = "migrar" })

  triggers = {
    paquete = data.archive_file.lambdas.output_base64sha256
  }
}

# ================= CRM: consola de administracion (Postgres + Mongo) =================
resource "aws_iam_role" "crm" {
  name               = "${local.name}-crm"
  assume_role_policy = data.aws_iam_policy_document.lambda_assume.json
  tags               = local.common_tags
}

resource "aws_iam_role_policy_attachment" "crm_vpc" {
  role       = aws_iam_role.crm.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaVPCAccessExecutionRole"
}

data "aws_iam_policy_document" "crm" {
  statement {
    sid       = "LeerSecretosDeLasBases"
    actions   = ["secretsmanager:GetSecretValue"]
    resources = [aws_secretsmanager_secret.pg_crm.arn, aws_secretsmanager_secret.mongo.arn]
  }

  # Documentos: subir y descargar con enlaces firmados
  statement {
    sid       = "Documentos"
    actions   = ["s3:PutObject", "s3:GetObject"]
    resources = ["${aws_s3_bucket.archivos.arn}/documentos/*"]
  }

  # Solo embeddings (para buscar y guardar conocimiento); la consola no habla con ningun modelo de lenguaje
  statement {
    sid       = "SoloEmbeddings"
    actions   = ["bedrock:InvokeModel"]
    resources = ["arn:aws:bedrock:${var.aws_region}::foundation-model/${var.embedding_model_id}"]
  }
}

resource "aws_iam_role_policy" "crm" {
  name   = "${local.name}-crm"
  role   = aws_iam_role.crm.id
  policy = data.aws_iam_policy_document.crm.json
}

resource "aws_cloudwatch_log_group" "crm" {
  name              = "/aws/lambda/${local.name}-crm"
  retention_in_days = 14
  tags              = local.common_tags
}

resource "aws_lambda_function" "crm" {
  function_name    = "${local.name}-crm"
  description      = "Consola CRM: administracion de todas las tablas, conocimiento y propiedades"
  role             = aws_iam_role.crm.arn
  handler          = "crm.lambda_handler"
  runtime          = "python3.12"
  architectures    = ["arm64"]
  timeout          = 29
  memory_size      = 512
  filename         = data.archive_file.lambdas.output_path
  source_code_hash = data.archive_file.lambdas.output_base64sha256

  vpc_config {
    subnet_ids         = aws_subnet.private[*].id
    security_group_ids = [aws_security_group.agentes.id]
  }

  environment {
    variables = {
      PG_SECRET_ARN    = aws_secretsmanager_secret.pg_crm.arn
      MONGO_SECRET_ARN = aws_secretsmanager_secret.mongo.arn
      EMBED_MODEL_ID   = var.embedding_model_id
      ARCHIVOS_BUCKET  = aws_s3_bucket.archivos.bucket
      REGION           = var.aws_region
    }
  }

  depends_on = [
    aws_cloudwatch_log_group.crm,
    aws_iam_role_policy.crm,
    aws_iam_role_policy_attachment.crm_vpc,
    aws_lambda_invocation.migrar,
  ]

  tags = local.common_tags
}
