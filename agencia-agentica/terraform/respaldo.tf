# Copia diaria de Postgres y Mongo a S3 (30 dias). Ver lambda_src/respaldo.py.
resource "aws_iam_role" "respaldo" {
  name               = "${local.name}-respaldo"
  assume_role_policy = data.aws_iam_policy_document.lambda_assume.json
  tags               = local.common_tags
}

resource "aws_iam_role_policy_attachment" "respaldo_vpc" {
  role       = aws_iam_role.respaldo.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaVPCAccessExecutionRole"
}

data "aws_iam_policy_document" "respaldo" {
  statement {
    sid       = "LeerSecretos"
    actions   = ["secretsmanager:GetSecretValue"]
    resources = [aws_secretsmanager_secret.pg_crm.arn, aws_secretsmanager_secret.mongo.arn]
  }

  statement {
    sid       = "EscribirYVerificarRespaldos"
    actions   = ["s3:PutObject", "s3:GetObject"]
    resources = ["${aws_s3_bucket.archivos.arn}/respaldos/*"]
  }
}

resource "aws_iam_role_policy" "respaldo" {
  name   = "${local.name}-respaldo"
  role   = aws_iam_role.respaldo.id
  policy = data.aws_iam_policy_document.respaldo.json
}

resource "aws_cloudwatch_log_group" "respaldo" {
  name              = "/aws/lambda/${local.name}-respaldo"
  retention_in_days = 14
  tags              = local.common_tags
}

resource "aws_lambda_function" "respaldo" {
  function_name    = "${local.name}-respaldo"
  description      = "Copia diaria de las bases a S3"
  role             = aws_iam_role.respaldo.arn
  handler          = "respaldo.lambda_handler"
  runtime          = "python3.12"
  architectures    = ["arm64"]
  timeout          = 300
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
      ARCHIVOS_BUCKET  = aws_s3_bucket.archivos.bucket
      REGION           = var.aws_region
    }
  }

  depends_on = [aws_cloudwatch_log_group.respaldo, aws_iam_role_policy.respaldo, aws_iam_role_policy_attachment.respaldo_vpc]
  tags       = local.common_tags
}

resource "aws_cloudwatch_event_rule" "respaldo" {
  name                = "${local.name}-respaldo-diario"
  schedule_expression = "cron(0 8 * * ? *)" # 3 a.m. hora de Colombia
  tags                = local.common_tags
}

resource "aws_cloudwatch_event_target" "respaldo" {
  rule = aws_cloudwatch_event_rule.respaldo.name
  arn  = aws_lambda_function.respaldo.arn
}

resource "aws_lambda_permission" "respaldo" {
  statement_id  = "AllowEventBridge"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.respaldo.function_name
  principal     = "events.amazonaws.com"
  source_arn    = aws_cloudwatch_event_rule.respaldo.arn
}

# Si la copia falla, avisa
resource "aws_cloudwatch_metric_alarm" "respaldo_fallo" {
  alarm_name          = "${local.name}-respaldo-fallo"
  alarm_description   = "La copia diaria de las bases fallo"
  namespace           = "AWS/Lambda"
  metric_name         = "Errors"
  dimensions          = { FunctionName = aws_lambda_function.respaldo.function_name }
  statistic           = "Sum"
  period              = 300
  evaluation_periods  = 1
  threshold           = 1
  comparison_operator = "GreaterThanOrEqualToThreshold"
  treat_missing_data  = "notBreaching"
  alarm_actions       = [aws_sns_topic.alertas.arn]
}

# La pagina sube y descarga documentos directo a S3 con enlaces firmados de corta duracion
resource "aws_s3_bucket_cors_configuration" "archivos" {
  bucket = aws_s3_bucket.archivos.id

  cors_rule {
    allowed_methods = ["PUT", "GET"]
    allowed_origins = ["https://${aws_cloudfront_distribution.front.domain_name}"]
    allowed_headers = ["content-type"]
    max_age_seconds = 3000
  }
}
