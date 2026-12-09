resource "random_password" "mongo_root" {
  length  = 32
  special = false
}

resource "random_password" "mongo_app" {
  length  = 32
  special = false
}

resource "random_password" "mongot" {
  length  = 32
  special = false
}

# Keyfile del replica set: 6 a 1024 caracteres base64.
resource "random_password" "mongo_keyfile" {
  length  = 128
  special = false
}

# Las lee la instancia al arrancar (.env) y, mas adelante, las Lambdas de los agentes (uri).
resource "aws_secretsmanager_secret" "mongo" {
  name                    = "${local.name}/mongo/${random_id.suffix.hex}"
  description             = "MongoDB de la agencia: usuarios, keyfile y URI de conexion"
  recovery_window_in_days = 7
  tags                    = local.common_tags
}

resource "aws_secretsmanager_secret_version" "mongo" {
  secret_id = aws_secretsmanager_secret.mongo.id
  secret_string = jsonencode({
    root_password   = random_password.mongo_root.result
    app_user        = "agencia_app"
    app_password    = random_password.mongo_app.result
    mongot_password = random_password.mongot.result
    keyfile         = random_password.mongo_keyfile.result
    host            = local.mongo_ip
    port            = 27017
    dbname          = "agencia"
    # directConnection: el replica set es de un solo nodo y su nombre interno (mongod) no resuelve fuera de Docker.
    uri = format(
      "mongodb://agencia_app:%s@%s:27017/agencia?authSource=agencia&directConnection=true",
      random_password.mongo_app.result,
      local.mongo_ip
    )
  })
}
