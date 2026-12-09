# ------------- PostgreSQL 16 (relacional: clientes, tareas, aprobaciones, propiedades, contratos...) -------------
resource "aws_security_group" "postgres" {
  name        = "${local.name}-postgres"
  description = "PostgreSQL: solo desde los agentes"
  vpc_id      = aws_vpc.main.id

  ingress {
    description     = "PostgreSQL desde los agentes"
    from_port       = 5432
    to_port         = 5432
    protocol        = "tcp"
    security_groups = [aws_security_group.agentes.id]
  }

  tags = merge(local.common_tags, { Name = "${local.name}-postgres" })
}

resource "aws_db_subnet_group" "main" {
  name       = "${local.name}-db"
  subnet_ids = aws_subnet.private[*].id
  tags       = merge(local.common_tags, { Name = "${local.name}-db-subnet" })
}

# Solo conexiones cifradas y registro de consultas lentas (mas de 1 s).
resource "aws_db_parameter_group" "main" {
  name   = "${local.name}-pg16"
  family = "postgres16"

  parameter {
    name         = "rds.force_ssl"
    value        = "1"
    apply_method = "pending-reboot"
  }

  parameter {
    name  = "log_min_duration_statement"
    value = "1000"
  }

  tags = local.common_tags
}

resource "aws_db_instance" "main" {
  identifier            = "${local.name}-pg"
  engine                = "postgres"
  engine_version        = "16"
  instance_class        = var.rds_instance_class
  allocated_storage     = var.rds_storage_gb
  max_allocated_storage = var.rds_max_storage_gb # autoescalado del disco hasta el tope
  storage_type          = "gp3"
  storage_encrypted     = true

  db_name  = "agencia"
  username = "agencia_admin"
  # AWS genera la clave del administrador y la guarda en Secrets Manager (no pasa por el state).
  manage_master_user_password = true

  db_subnet_group_name   = aws_db_subnet_group.main.name
  vpc_security_group_ids = [aws_security_group.postgres.id]
  parameter_group_name   = aws_db_parameter_group.main.name
  publicly_accessible    = false
  multi_az               = false # un solo nodo: son dos usuarios. Pasar a true si la agencia crece.

  backup_retention_period         = var.rds_backup_days
  backup_window                   = "07:00-08:00"
  maintenance_window              = "sun:08:30-sun:09:30"
  copy_tags_to_snapshot           = true
  deletion_protection             = true
  skip_final_snapshot             = false
  final_snapshot_identifier       = "${local.name}-pg-final"
  auto_minor_version_upgrade      = true
  enabled_cloudwatch_logs_exports = ["postgresql", "upgrade"]

  tags = merge(local.common_tags, { Name = "${local.name}-pg" })

  lifecycle {
    ignore_changes = [engine_version] # las versiones menores las aplica AWS en la ventana de mantenimiento
  }
}

# Usuario de la aplicacion (lo crea la Lambda db-admin y lo hace miembro de rol_asistente_interno).
resource "random_password" "pg_app" {
  length  = 32
  special = false
}

resource "aws_secretsmanager_secret" "pg_app" {
  name                    = "${local.name}/postgres-app/${random_id.suffix.hex}"
  description             = "Usuario de la aplicacion en PostgreSQL (rol_asistente_interno)"
  recovery_window_in_days = 7
  tags                    = local.common_tags
}

resource "aws_secretsmanager_secret_version" "pg_app" {
  secret_id = aws_secretsmanager_secret.pg_app.id
  secret_string = jsonencode({
    host     = aws_db_instance.main.address
    port     = aws_db_instance.main.port
    dbname   = "agencia"
    username = "agencia_asistente"
    password = random_password.pg_app.result
  })
}

# Usuario de la consola CRM (rol_crm): puede editar todo, borrar solo en tablas sin historia, y la bitacora solo se agrega.
resource "random_password" "pg_crm" {
  length  = 32
  special = false
}

resource "aws_secretsmanager_secret" "pg_crm" {
  name                    = "${local.name}/postgres-crm/${random_id.suffix.hex}"
  description             = "Usuario de la consola CRM en PostgreSQL (rol_crm)"
  recovery_window_in_days = 7
  tags                    = local.common_tags
}

resource "aws_secretsmanager_secret_version" "pg_crm" {
  secret_id = aws_secretsmanager_secret.pg_crm.id
  secret_string = jsonencode({
    host     = aws_db_instance.main.address
    port     = aws_db_instance.main.port
    dbname   = "agencia"
    username = "agencia_crm"
    password = random_password.pg_crm.result
  })
}
