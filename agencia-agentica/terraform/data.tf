data "aws_availability_zones" "available" {
  state = "available"
}

# Amazon Linux 2023 de la arquitectura elegida (las imagenes de mongod y mongot publican x86_64 y arm64).
data "aws_ami" "al2023" {
  most_recent = true
  owners      = ["amazon"]

  filter {
    name   = "name"
    values = ["al2023-ami-2023*-${var.mongo_arch == "arm64" ? "arm64" : "x86_64"}"]
  }

  filter {
    name   = "architecture"
    values = [var.mongo_arch]
  }

  filter {
    name   = "virtualization-type"
    values = ["hvm"]
  }
}
