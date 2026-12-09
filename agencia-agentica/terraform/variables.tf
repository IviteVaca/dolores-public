variable "aws_region" {
  type    = string
  default = "us-east-1"
}

variable "project_name" {
  type    = string
  default = "agencia"
}

variable "vpc_cidr" {
  type    = string
  default = "10.70.0.0/16"
}

variable "tags" {
  type    = map(string)
  default = {}
}

# ------------- MongoDB en Docker -------------
variable "mongo_instance_type" {
  description = "La cuenta esta en el plan gratuito de AWS: solo permite tipos 'free tier eligible'. m7i-flex.large (8 GB) es el unico con memoria suficiente para mongod + mongot (la documentacion de mongot ubica la categoria pequena en 8-16 GB). Con plan de pago: t4g.large (arm64) cuesta menos."
  type        = string
  default     = "m7i-flex.large"
}

variable "mongo_arch" {
  description = "Arquitectura de la instancia de Mongo: x86_64 (m7i-flex, t3...) o arm64 (t4g...). Debe coincidir con mongo_instance_type."
  type        = string
  default     = "x86_64"

  validation {
    condition     = contains(["x86_64", "arm64"], var.mongo_arch)
    error_message = "mongo_arch debe ser x86_64 o arm64."
  }
}

variable "mongo_data_volume_gb" {
  description = "Disco de datos (Docker data-root, datos de Mongo e indices de mongot). La documentacion pide dejar libre el 125% del indice para reconstruirlo."
  type        = number
  default     = 30
}

variable "compose_version" {
  type    = string
  default = "v5.8.0"
}

variable "compose_sha256" {
  description = "SHA-256 del binario docker-compose-linux-<arq> para la version fijada arriba (aarch64 = arm64)."
  type        = map(string)
  default = {
    x86_64  = "b8840f5008c447f41fce0a57ae3adeab42c89b1eb6e6012524bcabbfb4ffbaf6"
    aarch64 = "1a9c918b2fb49b9c87f0018c64b5abd0d30715155e98dc939779fbaee6c414d3"
  }
}

variable "nat_instance_type" {
  description = "Instancia NAT. t4g.micro es elegible en el plan gratuito y de sobra para dos usuarios."
  type        = string
  default     = "t4g.micro"
}

# ------------- PostgreSQL (RDS) -------------
variable "rds_instance_class" {
  description = "Graviton pequena: sobra para dos usuarios y decenas de miles de propiedades."
  type        = string
  default     = "db.t4g.micro"
}

variable "rds_backup_days" {
  description = "El plan gratuito de AWS solo permite 1 dia de copias. Con plan de pago subir a 7 (o mas)."
  type        = number
  default     = 1
}

variable "rds_storage_gb" {
  type    = number
  default = 20
}

variable "rds_max_storage_gb" {
  description = "Tope del autoescalado de disco (evita quedarse sin espacio sin intervencion)."
  type        = number
  default     = 100
}

# ------------- Asistente -------------
variable "bedrock_model_id" {
  description = "Perfil de inferencia del modelo del asistente. Sonnet 4.6 llama herramientas con mucha mas fiabilidad que Haiku 4.5 (que llego a decir que hizo cosas que no hizo). Haiku es ~3 veces mas barato: global.anthropic.claude-haiku-4-5-20251001-v1:0"
  type        = string
  default     = "global.anthropic.claude-sonnet-4-6"
}

variable "fallback_model_id" {
  description = "Modelo de respaldo cuando el principal esta saturado (limite de peticiones de la cuenta)."
  type        = string
  default     = "global.anthropic.claude-haiku-4-5-20251001-v1:0"
}

variable "embedding_model_id" {
  description = "Amazon Titan Text Embeddings V2 (1024 dimensiones: el indice vectorial de Mongo esta creado para ese tamano)."
  type        = string
  default     = "amazon.titan-embed-text-v2:0"
}

# ------------- Alertas y costos -------------
variable "alert_email" {
  description = "Correo que recibe alarmas y avisos de presupuesto. Vacio = se crean las alarmas pero nadie recibe el aviso."
  type        = string
  default     = "admin@example.com"
}

variable "monthly_budget_usd" {
  type    = number
  default = 100
}

variable "video_equipo" {
  description = "Tamano del equipo de CodeBuild que renderiza cada video (se paga por minuto)"
  type        = string
  default     = "BUILD_GENERAL1_LARGE"
}
