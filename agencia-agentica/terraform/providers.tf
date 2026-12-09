terraform {
  required_version = ">= 1.7.0"

  backend "s3" {
    bucket         = "ivitevaca-terraform-state-000000000000"
    key            = "agencia-agentica/terraform.tfstate"
    region         = "us-east-1"
    dynamodb_table = "terraform-state-lock"
    encrypt        = true
  }

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.0"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.5"
    }
  }
}

provider "aws" {
  region = var.aws_region
}
