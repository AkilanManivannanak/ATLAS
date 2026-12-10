variable "subscription_id" {
  description = "Azure subscription to deploy into."
  type        = string
}

variable "location" {
  description = "Azure region."
  type        = string
  default     = "eastus2"
}

variable "name" {
  description = "Prefix for every resource name."
  type        = string
  default     = "atlas"
}

variable "image" {
  description = "Container image built from Dockerfile.app."
  type        = string
}

variable "db_url_secret_id" {
  description = "Versionless Key Vault secret ID holding the workspace database URL, added out of band so its value never enters Terraform state. Empty means no shared database."
  type        = string
  default     = ""
}

variable "max_replicas" {
  description = "Upper bound on replicas, which caps cost."
  type        = number
  default     = 2
}
