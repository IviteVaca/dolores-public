# Estudio de piezas (videos, posters, PDF) y las tareas automaticas de Dolores.
data "archive_file" "estudio" {
  type        = "zip"
  source_dir  = "${path.module}/../build/estudio"
  output_path = "${path.module}/../build/estudio.zip"
}

# Pesa mas de 50 MB (ffmpeg): se sube a S3 y la Lambda lo toma de alli
resource "aws_s3_object" "estudio_zip" {
  bucket      = aws_s3_bucket.archivos.id
  key         = "despliegue/estudio.zip"
  source      = data.archive_file.estudio.output_path
  source_hash = data.archive_file.estudio.output_base64sha256
}

resource "aws_iam_role" "estudio" {
  name               = "${local.name}-estudio"
  assume_role_policy = data.aws_iam_policy_document.lambda_assume.json
  tags               = local.common_tags
}

resource "aws_iam_role_policy_attachment" "estudio_logs" {
  role       = aws_iam_role.estudio.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"
}

data "aws_iam_policy_document" "estudio" {
  statement {
    sid       = "SoloSusPiezas"
    actions   = ["s3:PutObject", "s3:GetObject"]
    resources = ["${aws_s3_bucket.archivos.arn}/piezas/*"]
  }

  statement {
    sid       = "Voz"
    actions   = ["polly:SynthesizeSpeech"]
    resources = ["*"]
  }
}

resource "aws_iam_role_policy" "estudio" {
  name   = "${local.name}-estudio"
  role   = aws_iam_role.estudio.id
  policy = data.aws_iam_policy_document.estudio.json
}

resource "aws_cloudwatch_log_group" "estudio" {
  name              = "/aws/lambda/${local.name}-estudio"
  retention_in_days = 14
  tags              = local.common_tags
}

# Fuera de la VPC: no toca las bases de datos
resource "aws_lambda_function" "estudio" {
  function_name    = "${local.name}-estudio"
  description      = "Videos animados con voz, posters y PDF con la marca"
  role             = aws_iam_role.estudio.arn
  handler          = "estudio.lambda_handler"
  runtime          = "python3.12"
  architectures    = ["arm64"]
  timeout          = 300
  memory_size      = 2048
  s3_bucket        = aws_s3_object.estudio_zip.bucket
  s3_key           = aws_s3_object.estudio_zip.key
  source_code_hash = data.archive_file.estudio.output_base64sha256

  ephemeral_storage {
    size = 1024
  }

  environment {
    variables = {
      BUCKET = aws_s3_bucket.archivos.bucket
      REGION = var.aws_region
    }
  }

  depends_on = [aws_cloudwatch_log_group.estudio, aws_iam_role_policy.estudio]
  tags       = local.common_tags
}

# Si falla en segundo plano, no reintentar (se pagaria dos veces la voz)
resource "aws_lambda_function_event_invoke_config" "estudio" {
  function_name          = aws_lambda_function.estudio.function_name
  maximum_retry_attempts = 0
}

# ------------- Autonomia: revisar competidores cada lunes y proponer cada manana -------------
locals {
  tareas_automaticas = {
    vigilar  = "cron(0 12 ? * MON *)" # lunes 7 a.m. Colombia
    proponer = "cron(30 12 * * ? *)"  # cada dia 7:30 a.m. Colombia
  }
}

resource "aws_cloudwatch_event_rule" "tarea" {
  for_each            = local.tareas_automaticas
  name                = "${local.name}-${each.key}"
  schedule_expression = each.value
  tags                = local.common_tags
}

resource "aws_cloudwatch_event_target" "tarea" {
  for_each = local.tareas_automaticas
  rule     = aws_cloudwatch_event_rule.tarea[each.key].name
  arn      = aws_lambda_function.asistente.arn
  input    = jsonencode({ accion = each.key })
}

resource "aws_lambda_permission" "tarea" {
  for_each      = local.tareas_automaticas
  statement_id  = "AllowEventBridge-${each.key}"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.asistente.function_name
  principal     = "events.amazonaws.com"
  source_arn    = aws_cloudwatch_event_rule.tarea[each.key].arn
}
