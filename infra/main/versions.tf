terraform {
  required_version = ">= 1.10"
  required_providers {
    aws = { source = "hashicorp/aws", version = "~> 6.0" }
  }
  # Local state (no S3, by decision). Path is passed by scripts/tf.sh: -backend-config="path=$HOME/.verdict-state/main.tfstate"
  backend "local" {}
}

provider "aws" {
  region  = "ap-south-1"
  profile = "verdict"
  default_tags {
    tags = { project = "verdict", milestone = "demo", teardown = "same-day" }
  }
}

data "aws_caller_identity" "me" {}
data "aws_region" "here" {}
