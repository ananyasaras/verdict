# One table, provisioned at the WHOLE free allowance (25 RCU / 25 WCU), no GSI, no backups/PITR (they are billed), AWS-owned encryption key (free).
resource "aws_dynamodb_table" "verdict" {
  name           = "verdict"
  billing_mode   = "PROVISIONED"
  read_capacity  = 25
  write_capacity = 25
  hash_key       = "PK"
  range_key      = "SK"
  table_class    = "STANDARD"

  attribute {
    name = "PK"
    type = "S"
  }
  attribute {
    name = "SK"
    type = "S"
  }

  # Sessions carry `ttl` (expiry + 1 h): expired sessions are cleaned up for free. Correctness never depends on it (sessions are also checked against `expires`).
  ttl {
    attribute_name = "ttl"
    enabled        = true
  }

  point_in_time_recovery {
    enabled = false
  }
  deletion_protection_enabled = false # a demo table must be destroyable by teardown
}
