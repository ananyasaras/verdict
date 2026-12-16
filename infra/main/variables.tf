variable "judge_zip" {
  type    = string
  default = "../../build/judge.zip"        # scripts/build_judge_zip.sh
}
variable "layer_zip" {
  type    = string
  default = "../../build/cpp-toolchain-layer.zip"   # scripts/build_cpp_layer.sh
}
variable "judge_memory_mb" {
  type    = number
  default = 1024
}
variable "judge_timeout_s" {
  type    = number
  default = 30
}
