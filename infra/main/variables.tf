variable "judge_zip" {
  type    = string
  default = "../../build/judge.zip" # scripts/build_judge_zip.sh
}
variable "layer_zip" {
  type    = string
  default = "../../build/cpp-toolchain-layer.zip" # scripts/build_cpp_layer.sh
}
variable "judge_memory_mb" {
  type    = number
  default = 1024
}
variable "judge_timeout_s" {
  type    = number
  default = 30
}

variable "api_zip" {
  type    = string
  default = "../../build/api.zip" # scripts/build_app_zips.sh
}
variable "dispatcher_zip" {
  type    = string
  default = "../../build/dispatcher.zip"
}
variable "tests_layer_zip" {
  type    = string
  default = "../../build/sample-tests-layer.zip" # public sample problem; a real contest uses scripts/pack_tests.py on data/hidden_tests
}
variable "contest_id" {
  type    = string
  default = "club"
}
variable "invite_code_sha256" {
  type        = string
  sensitive   = true
  description = "SHA-256 (64 hex) of the invite code, from scripts/make_invite.py. Pass as TF_VAR_invite_code_sha256; never put it in a tfvars file in git."
  validation {
    condition     = can(regex("^[0-9a-fA-F]{64}$", var.invite_code_sha256))
    error_message = "invite_code_sha256 must be 64 hex characters (the SHA-256 of the invite code)."
  }
}
variable "dispatcher_enabled" {
  type        = bool
  default     = true
  description = "Event source mapping on/off. Off = nothing polls the queue (SQS idle polling cost is unverified): enable only for the demo window."
}
variable "dlq_drain_enabled" {
  type        = bool
  default     = false
  description = "Second mapping that finishes dead-lettered submissions as internal errors. Off by default: it adds idle polling of a second queue."
}
