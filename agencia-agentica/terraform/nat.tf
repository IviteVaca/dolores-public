# ------------- Salida a Internet con una instancia NAT (en vez de NAT Gateway) -------------
# Ahorra ~$26 al mes. Contra: es una sola maquina (si cae, las Lambdas pierden salida hasta que se recupere sola;
# la alarma de abajo la recupera) y su ancho de banda es el de una t4g.micro, de sobra para dos usuarios.
# Las llamadas a S3 NO pasan por aqui: tienen su endpoint gratuito (abajo).
data "aws_ami" "al2023_arm64" {
  most_recent = true
  owners      = ["amazon"]

  filter {
    name   = "name"
    values = ["al2023-ami-2023*-arm64"]
  }

  filter {
    name   = "architecture"
    values = ["arm64"]
  }
}

resource "aws_security_group" "nat" {
  name        = "${local.name}-nat"
  description = "Instancia NAT: acepta trafico de la VPC y sale a Internet"
  vpc_id      = aws_vpc.main.id

  ingress {
    description = "Todo lo que viene de la VPC"
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = [var.vpc_cidr]
  }

  egress {
    description = "Salida a Internet"
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }

  tags = merge(local.common_tags, { Name = "${local.name}-nat" })
}

resource "aws_iam_role" "nat" {
  name               = "${local.name}-nat-ec2"
  assume_role_policy = data.aws_iam_policy_document.ec2_assume.json
  tags               = local.common_tags
}

resource "aws_iam_role_policy_attachment" "nat_ssm" {
  role       = aws_iam_role.nat.name
  policy_arn = "arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore"
}

resource "aws_iam_instance_profile" "nat" {
  name = "${local.name}-nat-ec2"
  role = aws_iam_role.nat.name
}

resource "aws_instance" "nat" {
  ami                         = data.aws_ami.al2023_arm64.id
  instance_type               = var.nat_instance_type
  subnet_id                   = aws_subnet.public[0].id
  vpc_security_group_ids      = [aws_security_group.nat.id]
  iam_instance_profile        = aws_iam_instance_profile.nat.name
  associate_public_ip_address = true
  source_dest_check           = false # imprescindible para reenviar trafico de otras maquinas

  metadata_options {
    http_tokens = "required"
  }

  root_block_device {
    volume_size = 8
    volume_type = "gp3"
    encrypted   = true
  }

  user_data = <<-EOT
    #!/bin/bash
    set -euxo pipefail
    dnf install -y iptables-services
    echo "net.ipv4.ip_forward = 1" > /etc/sysctl.d/90-nat.conf
    sysctl --system
    IFACE=$(ip -o -4 route show to default | awk '{print $5}' | head -1)
    iptables -t nat -A POSTROUTING -o "$IFACE" -s ${var.vpc_cidr} -j MASQUERADE
    iptables -P FORWARD ACCEPT
    service iptables save
    systemctl enable --now iptables
  EOT

  user_data_replace_on_change = true

  tags = merge(local.common_tags, { Name = "${local.name}-nat" })

  depends_on = [aws_internet_gateway.main]
}

# Si la maquina falla, AWS la recupera sola (misma instancia, misma configuracion).
resource "aws_cloudwatch_metric_alarm" "nat_estado" {
  alarm_name          = "${local.name}-nat-chequeo-fallido"
  alarm_description   = "La instancia NAT fallo su chequeo: se intenta recuperar sola"
  namespace           = "AWS/EC2"
  metric_name         = "StatusCheckFailed_System"
  dimensions          = { InstanceId = aws_instance.nat.id }
  statistic           = "Maximum"
  period              = 60
  evaluation_periods  = 2
  threshold           = 1
  comparison_operator = "GreaterThanOrEqualToThreshold"
  alarm_actions       = [aws_sns_topic.alertas.arn, "arn:aws:automate:${var.aws_region}:ec2:recover"]
}

# S3 sin pasar por el NAT (gratis): adjuntos, archivos y enlaces firmados.
resource "aws_vpc_endpoint" "s3" {
  vpc_id            = aws_vpc.main.id
  service_name      = "com.amazonaws.${var.aws_region}.s3"
  vpc_endpoint_type = "Gateway"
  route_table_ids   = [aws_route_table.private.id]
  tags              = merge(local.common_tags, { Name = "${local.name}-s3-endpoint" })
}

# Direccion de salida FIJA: es la que se le entrega a quien deba autorizar nuestras consultas.
resource "aws_eip" "nat" {
  domain   = "vpc"
  instance = aws_instance.nat.id
  tags     = merge(local.common_tags, { Name = "${local.name}-salida" })
}

output "direccion_de_salida" {
  value = aws_eip.nat.public_ip
}
