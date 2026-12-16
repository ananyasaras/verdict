# A VPC with NOTHING in it that leads out: no internet gateway, no NAT, no endpoints, no public IPs,
# no DNS resolver (the VPC resolver can resolve public names, which would be a DNS exfiltration channel).
data "aws_availability_zones" "az" { state = "available" }

resource "aws_vpc" "judge" {
  cidr_block           = "10.77.0.0/16"
  enable_dns_support   = false
  enable_dns_hostnames = false
  tags                 = { Name = "verdict-judge-isolated" }
}

resource "aws_subnet" "judge" {
  count                   = 2
  vpc_id                  = aws_vpc.judge.id
  cidr_block              = cidrsubnet(aws_vpc.judge.cidr_block, 8, count.index)
  availability_zone       = data.aws_availability_zones.az.names[count.index]
  map_public_ip_on_launch = false
  tags                    = { Name = "verdict-judge-isolated-${count.index}" }
}

# SG with no ingress and no egress rules (Terraform removes AWS's default allow-all egress).
resource "aws_security_group" "judge" {
  name        = "verdict-judge-no-traffic"
  description = "No inbound, no outbound"
  vpc_id      = aws_vpc.judge.id
}

# Lock down the VPC's default SG too (no rules), so nothing can be attached to it by accident.
resource "aws_default_security_group" "lockdown" {
  vpc_id = aws_vpc.judge.id
}
