# Videos en la nube: CodeBuild prende un equipo por cada video, lo renderiza con Remotion y se apaga.
# Sin servidores encendidos: solo se pagan los minutos de cada video.
# El proyecto de video se publica con scripts/publicar_video.py (despliegue/video.zip).

# Voz de ElevenLabs. El valor real lo carga scripts/publicar_video.py desde el .env; Terraform no lo toca.
resource "aws_ssm_parameter" "voz" {
  for_each    = toset(["ELEVENLABS_API_KEY", "ELEVENLABS_VOICE_ID", "ELEVENLABS_MODEL"])
  name        = "/${local.name}/elevenlabs/${each.key}"
  description = "Voz clonada para los videos"
  type        = "SecureString"
  value       = "PENDIENTE"
  tags        = local.common_tags

  lifecycle {
    ignore_changes = [value]
  }
}

resource "aws_cloudwatch_log_group" "video" {
  name              = "/aws/codebuild/${local.name}-video"
  retention_in_days = 14
  tags              = local.common_tags
}

data "aws_iam_policy_document" "video_assume" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["codebuild.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "video" {
  name               = "${local.name}-video"
  assume_role_policy = data.aws_iam_policy_document.video_assume.json
  tags               = local.common_tags
}

data "aws_iam_policy_document" "video" {
  statement {
    sid       = "Registros"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.video.arn}:*"]
  }

  statement {
    sid       = "ElProyecto"
    actions   = ["s3:GetObject", "s3:GetObjectVersion"]
    resources = ["${aws_s3_bucket.archivos.arn}/despliegue/video.zip"]
  }

  statement {
    sid       = "UbicarElBucket"
    actions   = ["s3:GetBucketLocation"]
    resources = [aws_s3_bucket.archivos.arn]
  }

  statement {
    sid       = "SusPiezasYSuCola"
    actions   = ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"]
    resources = ["${aws_s3_bucket.archivos.arn}/piezas/*", "${aws_s3_bucket.archivos.arn}/trabajos-video/*"]
  }

  statement {
    sid       = "LeerLaVoz"
    actions   = ["ssm:GetParameters"]
    resources = [for p in aws_ssm_parameter.voz : p.arn]
  }
}

resource "aws_iam_role_policy" "video" {
  name   = "${local.name}-video"
  role   = aws_iam_role.video.id
  policy = data.aws_iam_policy_document.video.json
}

resource "aws_codebuild_project" "video" {
  name          = "${local.name}-video"
  description   = "Renderiza un video aprobado en el chat (un equipo por video)"
  service_role  = aws_iam_role.video.arn
  build_timeout = 40

  artifacts {
    type = "NO_ARTIFACTS"
  }

  environment {
    compute_type = var.video_equipo
    image        = "aws/codebuild/standard:7.0"
    type         = "LINUX_CONTAINER"

    environment_variable {
      name  = "DOLORES_BUCKET"
      value = aws_s3_bucket.archivos.bucket
    }
    environment_variable {
      name  = "RENDER_GL" # sin tarjeta grafica: dibuja el 3D por software
      value = "swangle"
    }
    environment_variable {
      name  = "JOB_ID" # lo pone el asistente en cada video
      value = "prueba"
    }
    dynamic "environment_variable" {
      for_each = aws_ssm_parameter.voz
      content {
        name  = environment_variable.key
        value = environment_variable.value.name
        type  = "PARAMETER_STORE"
      }
    }
  }

  logs_config {
    cloudwatch_logs {
      group_name = aws_cloudwatch_log_group.video.name
    }
  }

  source {
    type      = "S3"
    location  = "${aws_s3_bucket.archivos.bucket}/despliegue/video.zip"
    buildspec = <<-YAML
      version: 0.2
      env:
        shell: bash
      phases:
        install:
          runtime-versions:
            nodejs: 22
            python: 3.12
          commands:
            - |
              paso() { if [ "$JOB_ID" != "prueba" ]; then echo "{\"estado\":\"generando\",\"tipo\":\"video\",\"archivos\":[],\"paso\":\"$1\",\"progreso\":$2}" | aws s3 cp - "s3://$DOLORES_BUCKET/piezas/$JOB_ID/estado.json" --content-type application/json; fi; }
              paso "Prendiendo el equipo en la nube" 3
              apt-get update -qq && apt-get install -y -qq libnss3 libdbus-1-3 libatk1.0-0 libasound2 libxrandr2 libxkbcommon-dev libxfixes3 libxcomposite1 libxdamage1 libgbm-dev libatk-bridge2.0-0 libcairo2 libpango-1.0-0 libcups2 > /dev/null
              paso "Instalando el estudio" 6
              pip install -q boto3 requests python-dotenv numpy
              npm ci --no-audit --no-fund --loglevel=error
              npx remotion browser ensure
        build:
          commands:
            - |
              if [ "$JOB_ID" = "prueba" ]; then python scripts/runner_dolores.py --prueba; else python scripts/runner_dolores.py --trabajo "$JOB_ID"; fi
    YAML
  }

  tags = local.common_tags
}
