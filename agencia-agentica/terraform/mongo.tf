# ------------- Rol de la instancia (SSM para entrar sin SSH, leer su secreto) -------------
data "aws_iam_policy_document" "ec2_assume" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["ec2.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "mongo" {
  name               = "${local.name}-mongo-ec2"
  assume_role_policy = data.aws_iam_policy_document.ec2_assume.json
  tags               = local.common_tags
}

resource "aws_iam_role_policy_attachment" "mongo_ssm" {
  role       = aws_iam_role.mongo.name
  policy_arn = "arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore"
}

data "aws_iam_policy_document" "mongo_secretos" {
  statement {
    sid       = "LeerSecretoDeMongo"
    actions   = ["secretsmanager:GetSecretValue"]
    resources = [aws_secretsmanager_secret.mongo.arn]
  }
}

resource "aws_iam_role_policy" "mongo_secretos" {
  name   = "${local.name}-mongo-secretos"
  role   = aws_iam_role.mongo.id
  policy = data.aws_iam_policy_document.mongo_secretos.json
}

resource "aws_iam_instance_profile" "mongo" {
  name = "${local.name}-mongo-ec2"
  role = aws_iam_role.mongo.name
}

# ------------- Disco de datos -------------
resource "aws_ebs_volume" "mongo_data" {
  availability_zone = aws_subnet.private[0].availability_zone
  size              = var.mongo_data_volume_gb
  type              = "gp3"
  encrypted         = true

  tags = merge(local.common_tags, {
    Name   = "${local.name}-mongo-data"
    Backup = "mongo"
  })

  lifecycle {
    prevent_destroy = true # contiene los datos de clientes: para borrarlo hay que quitar esta linea a proposito
  }
}

# ------------- Instancia -------------
resource "aws_instance" "mongo" {
  ami                    = data.aws_ami.al2023.id
  instance_type          = var.mongo_instance_type
  subnet_id              = aws_subnet.private[0].id
  private_ip             = local.mongo_ip
  vpc_security_group_ids = [aws_security_group.mongo.id]
  iam_instance_profile   = aws_iam_instance_profile.mongo.name

  disable_api_termination = true

  metadata_options {
    http_endpoint = "enabled"
    http_tokens   = "required"
  }

  root_block_device {
    volume_type = "gp3"
    volume_size = 20
    encrypted   = true
  }

  # gzip: el limite de user_data es 16 KB y los archivos de Mongo suman mas de eso en texto plano.
  user_data_base64 = base64gzip(local.user_data)

  tags = merge(local.common_tags, { Name = "${local.name}-mongo" })

  # Instancia con estado: una AMI nueva o un cambio en los scripts no deben recrearla.
  lifecycle {
    ignore_changes = [ami, user_data_base64]
  }

  depends_on = [aws_route.private_nat]
}

resource "aws_volume_attachment" "mongo_data" {
  device_name                    = "/dev/sdf"
  volume_id                      = aws_ebs_volume.mongo_data.id
  instance_id                    = aws_instance.mongo.id
  stop_instance_before_detaching = true
}

# ------------- Copias de seguridad: snapshot diario del disco, 14 dias -------------
data "aws_iam_policy_document" "dlm_assume" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["dlm.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "dlm" {
  name               = "${local.name}-dlm"
  assume_role_policy = data.aws_iam_policy_document.dlm_assume.json
  tags               = local.common_tags
}

resource "aws_iam_role_policy_attachment" "dlm" {
  role       = aws_iam_role.dlm.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSDataLifecycleManagerServiceRole"
}

resource "aws_dlm_lifecycle_policy" "mongo" {
  description        = "Snapshot diario del disco de datos de Mongo"
  execution_role_arn = aws_iam_role.dlm.arn
  state              = "ENABLED"

  policy_details {
    resource_types = ["VOLUME"]
    target_tags    = { Backup = "mongo" }

    schedule {
      name = "diario"

      create_rule {
        interval      = 24
        interval_unit = "HOURS"
        times         = ["07:00"]
      }

      retain_rule {
        count = 7
      }

      copy_tags = true
    }
  }

  tags = local.common_tags
}
