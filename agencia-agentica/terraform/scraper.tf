# Scraper de tax deed en la nube: CodeBuild lo prende por corrida y se apaga. Sin servidores encendidos.

data "archive_file" "scraper" {
  type        = "zip"
  source_dir  = "${path.module}/../scraper"
  output_path = "${path.module}/../build/scraper.zip"
  excludes    = ["__pycache__", "taxdeed/__pycache__", "fuentes/__pycache__"]
}

resource "aws_s3_object" "scraper_zip" {
  bucket      = aws_s3_bucket.archivos.id
  key         = "despliegue/scraper.zip"
  source      = data.archive_file.scraper.output_path
  source_hash = data.archive_file.scraper.output_base64sha256
}

# Cuenta de RealAuction. El valor real lo escribe una persona en la consola de AWS; Terraform no lo toca.
resource "aws_ssm_parameter" "realauction" {
  for_each    = toset(["usuario", "clave"])
  name        = "/${local.name}/realauction/${each.key}"
  description = "Cuenta de RealAuction para el scraper"
  type        = "SecureString"
  value       = "PENDIENTE"
  tags        = local.common_tags

  lifecycle {
    ignore_changes = [value]
  }
}

resource "aws_cloudwatch_log_group" "scraper" {
  name              = "/aws/codebuild/${local.name}-scraper"
  retention_in_days = 14
  tags              = local.common_tags
}

resource "aws_iam_role" "scraper" {
  name               = "${local.name}-scraper"
  assume_role_policy = data.aws_iam_policy_document.video_assume.json # mismo principal: CodeBuild
  tags               = local.common_tags
}

data "aws_iam_policy_document" "scraper" {
  statement {
    sid       = "Registros"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.scraper.arn}:*"]
  }

  statement {
    sid       = "ElCodigo"
    actions   = ["s3:GetObject", "s3:GetObjectVersion"]
    resources = ["${aws_s3_bucket.archivos.arn}/despliegue/scraper.zip"]
  }

  statement {
    sid       = "UbicarElBucket"
    actions   = ["s3:GetBucketLocation", "s3:ListBucket"]
    resources = [aws_s3_bucket.archivos.arn]
  }

  statement {
    sid       = "SusDatos"
    actions   = ["s3:GetObject", "s3:PutObject"]
    resources = ["${aws_s3_bucket.archivos.arn}/taxdeed/*"]
  }

  statement {
    sid       = "LeerLaCuenta"
    actions   = ["ssm:GetParameters"]
    resources = [for p in aws_ssm_parameter.realauction : p.arn]
  }

  statement {
    sid       = "CargarALasBases"
    actions   = ["lambda:InvokeFunction"]
    resources = [aws_lambda_function.asistente.arn]
  }
}

resource "aws_iam_role_policy" "scraper" {
  name   = "${local.name}-scraper"
  role   = aws_iam_role.scraper.id
  policy = data.aws_iam_policy_document.scraper.json
}

# El scraper sale a Internet por la misma direccion fija (subredes privadas -> NAT)
resource "aws_security_group" "scraper" {
  name        = "${local.name}-scraper"
  description = "Scraper: solo sale"
  vpc_id      = aws_vpc.main.id

  egress {
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }

  tags = local.common_tags
}

resource "aws_iam_role_policy" "scraper_red" {
  name = "${local.name}-scraper-red"
  role = aws_iam_role.scraper.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = ["ec2:CreateNetworkInterface", "ec2:DescribeNetworkInterfaces", "ec2:DeleteNetworkInterface", "ec2:DescribeSubnets", "ec2:DescribeSecurityGroups", "ec2:DescribeDhcpOptions", "ec2:DescribeVpcs"]
        Resource = "*"
      },
      {
        Effect    = "Allow"
        Action    = "ec2:CreateNetworkInterfacePermission"
        Resource  = "arn:aws:ec2:${var.aws_region}:${data.aws_caller_identity.current.account_id}:network-interface/*"
        Condition = { StringEquals = { "ec2:AuthorizedService" = "codebuild.amazonaws.com" } }
      }
    ]
  })
}

resource "aws_codebuild_project" "scraper" {
  name                   = "${local.name}-scraper"
  description            = "Una corrida del scraper de tax deed"
  service_role           = aws_iam_role.scraper.arn
  build_timeout          = 60
  concurrent_build_limit = 1 # una corrida a la vez: comparten el estado

  artifacts {
    type = "NO_ARTIFACTS"
  }

  vpc_config {
    vpc_id             = aws_vpc.main.id
    subnets            = aws_subnet.private[*].id
    security_group_ids = [aws_security_group.scraper.id]
  }

  environment {
    compute_type = "BUILD_GENERAL1_SMALL"
    image        = "aws/codebuild/standard:7.0"
    type         = "LINUX_CONTAINER"

    environment_variable {
      name  = "BUCKET"
      value = aws_s3_bucket.archivos.bucket
    }
    environment_variable {
      name  = "IMPORTADOR"
      value = aws_lambda_function.asistente.function_name
    }
    environment_variable {
      name  = "PERMITIR_FL"
      value = var.scraper_florida ? "si" : "no"
    }
    environment_variable {
      name  = "ORIGEN"
      value = "texas"
    }
    environment_variable {
      name  = "RA_USER"
      value = aws_ssm_parameter.realauction["usuario"].name
      type  = "PARAMETER_STORE"
    }
    environment_variable {
      name  = "RA_PASS"
      value = aws_ssm_parameter.realauction["clave"].name
      type  = "PARAMETER_STORE"
    }
  }

  logs_config {
    cloudwatch_logs {
      group_name = aws_cloudwatch_log_group.scraper.name
    }
  }

  source {
    type      = "S3"
    location  = "${aws_s3_bucket.archivos.bucket}/despliegue/scraper.zip"
    buildspec = <<-YAML
      version: 0.2
      phases:
        install:
          runtime-versions:
            python: 3.12
          commands:
            - pip install -q -r requirements.txt
        build:
          commands:
            - python job_nube.py
    YAML
  }

  depends_on = [aws_s3_object.scraper_zip, aws_iam_role_policy.scraper_red]
  tags       = local.common_tags
}

# Corrida diaria de Texas, apagada hasta que se decida (variable scraper_automatico)
resource "aws_cloudwatch_event_rule" "scraper" {
  name                = "${local.name}-scraper-diario"
  schedule_expression = "cron(0 11 * * ? *)" # 6 a.m. Colombia
  state               = var.scraper_automatico ? "ENABLED" : "DISABLED"
  tags                = local.common_tags
}

data "aws_iam_policy_document" "eventos_assume" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["events.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "scraper_diario" {
  name               = "${local.name}-scraper-diario"
  assume_role_policy = data.aws_iam_policy_document.eventos_assume.json
  tags               = local.common_tags
}

resource "aws_iam_role_policy" "scraper_diario" {
  name = "${local.name}-scraper-diario"
  role = aws_iam_role.scraper_diario.id
  policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Effect = "Allow", Action = "codebuild:StartBuild", Resource = aws_codebuild_project.scraper.arn }]
  })
}

resource "aws_cloudwatch_event_target" "scraper" {
  rule     = aws_cloudwatch_event_rule.scraper.name
  arn      = aws_codebuild_project.scraper.arn
  role_arn = aws_iam_role.scraper_diario.arn
}

variable "scraper_florida" {
  description = "Activar Florida (RealAuction). Poner en true solo despues de revisar sus terminos y cargar la cuenta"
  type        = bool
  default     = true # activada el 2026-11-26: la persona responsable confirmo tener autorizacion
}

variable "scraper_automatico" {
  description = "Correr el scraper todos los dias"
  type        = bool
  default     = false
}
