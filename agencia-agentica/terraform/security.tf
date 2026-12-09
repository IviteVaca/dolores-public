# Grupo que se les pone a las Lambdas y servicios de los agentes cuando existan.
resource "aws_security_group" "agentes" {
  name        = "${local.name}-agentes"
  description = "Servicios de los agentes: pueden hablar con Mongo"
  vpc_id      = aws_vpc.main.id

  egress {
    description = "Salida a Internet y a las bases de datos"
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }

  tags = merge(local.common_tags, { Name = "${local.name}-agentes" })
}

# Mongo solo acepta conexiones de los agentes. Sin SSH: se entra por SSM.
resource "aws_security_group" "mongo" {
  name        = "${local.name}-mongo"
  description = "MongoDB en Docker: solo desde los agentes"
  vpc_id      = aws_vpc.main.id

  ingress {
    description     = "MongoDB desde los agentes"
    from_port       = 27017
    to_port         = 27017
    protocol        = "tcp"
    security_groups = [aws_security_group.agentes.id]
  }

  egress {
    description = "Salida (NAT): imagenes de Docker, Secrets Manager, SSM"
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }

  tags = merge(local.common_tags, { Name = "${local.name}-mongo" })
}
