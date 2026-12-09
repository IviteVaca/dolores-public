# Tokens de la Hostinger Mail API (uno por orden de correo). Parameter Store: gratis y cifrado.
# Terraform solo crea el hueco: el valor real se pega a mano en la consola de AWS y Terraform no lo toca.
resource "aws_ssm_parameter" "correo" {
  for_each    = toset(["construccion", "investment", "associates"])
  name        = "/${local.name}/hostinger/${each.key}"
  description = "Token de Hostinger Mail API para los buzones de ${each.key}"
  type        = "SecureString"
  value       = "PENDIENTE"
  tags        = local.common_tags

  lifecycle {
    ignore_changes = [value]
  }
}

output "pegar_tokens_de_correo" {
  description = "Consola donde se pega cada token (editar el parametro y reemplazar PENDIENTE)"
  value       = "https://${var.aws_region}.console.aws.amazon.com/systems-manager/parameters?region=${var.aws_region}"
}
