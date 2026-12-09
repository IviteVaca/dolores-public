output "vpc_id" {
  value = aws_vpc.main.id
}

output "private_subnet_ids" {
  value = aws_subnet.private[*].id
}

output "agentes_security_group_id" {
  description = "Pongaselo a las Lambdas y servicios de los agentes para que lleguen a las bases de datos"
  value       = aws_security_group.agentes.id
}

output "mongo_instance_id" {
  value = aws_instance.mongo.id
}

output "mongo_private_ip" {
  value = local.mongo_ip
}

output "mongo_secret_arn" {
  description = "Usuarios, keyfile y URI de conexion"
  value       = aws_secretsmanager_secret.mongo.arn
}

output "entrar_a_la_instancia" {
  value = "aws ssm start-session --target ${aws_instance.mongo.id} --region ${var.aws_region}"
}

output "postgres_endpoint" {
  value = aws_db_instance.main.address
}

output "postgres_admin_secret_arn" {
  description = "Clave del administrador (la genera y rota RDS)"
  value       = aws_db_instance.main.master_user_secret[0].secret_arn
}

output "postgres_app_secret_arn" {
  value = aws_secretsmanager_secret.pg_app.arn
}

output "bucket_archivos" {
  value = aws_s3_bucket.archivos.bucket
}

output "bucket_front" {
  value = aws_s3_bucket.front.bucket
}

output "url_asistente" {
  description = "Pagina del asistente (HTTPS)"
  value       = "https://${aws_cloudfront_distribution.front.domain_name}"
}

output "api_url" {
  value = aws_apigatewayv2_api.main.api_endpoint
}

output "cognito_user_pool_id" {
  value = aws_cognito_user_pool.main.id
}

output "cognito_client_id" {
  value = aws_cognito_user_pool_client.web.id
}

output "crear_usuario" {
  description = "Plantilla para dar de alta a un usuario (cambiar el correo y la clave temporal)"
  value       = "aws cognito-idp admin-create-user --user-pool-id ${aws_cognito_user_pool.main.id} --username CORREO --user-attributes Name=email,Value=CORREO Name=email_verified,Value=true --temporary-password 'CLAVE-TEMPORAL-12+' --region ${var.aws_region}"
}
