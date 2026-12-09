locals {
  name = var.project_name

  common_tags = merge(
    {
      Project   = "agencia-agentica"
      ManagedBy = "Terraform"
    },
    var.tags
  )

  # IP fija: el URI que se guarda en Secrets Manager no cambia si se recrea la instancia.
  mongo_ip = cidrhost(aws_subnet.private[0].cidr_block, 10)

  user_data = templatefile("${path.module}/user_data.sh.tftpl", {
    region              = var.aws_region
    secret_arn          = aws_secretsmanager_secret.mongo.arn
    volume_id_sin_guion = replace(aws_ebs_volume.mongo_data.id, "-", "")
    compose_version     = var.compose_version
    compose_arch        = var.mongo_arch == "arm64" ? "aarch64" : "x86_64"
    compose_sha256      = var.compose_sha256[var.mongo_arch == "arm64" ? "aarch64" : "x86_64"]
    compose_yml         = file("${path.module}/../mongo/docker-compose.yml")
    mongod_conf         = file("${path.module}/../mongo/mongod.conf")
    mongot_yml          = file("${path.module}/../mongo/mongot.yml")
    bootstrap_js        = file("${path.module}/../mongo/bootstrap.js")
    init_collections_js = file("${path.module}/../mongo/init-collections.js")
  })
}

resource "random_id" "suffix" {
  byte_length = 3
}
