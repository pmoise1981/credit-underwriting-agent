variable "aws_region" {
  type    = string
  default = "us-east-1"
}

variable "project_name" {
  type    = string
  default = "underwriting-agent"
}

variable "image_tag" {
  type        = string
  description = "Tag of the container image to run (deploy.sh sets it)"
  default     = "latest"
}
