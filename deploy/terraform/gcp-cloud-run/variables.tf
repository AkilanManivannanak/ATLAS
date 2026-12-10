variable "project_id" {
  description = "GCP project to deploy into."
  type        = string
}

variable "region" {
  description = "Region for Cloud Run and Artifact Registry."
  type        = string
  default     = "us-central1"
}

variable "image" {
  description = "Container image built from Dockerfile.app, e.g. us-central1-docker.pkg.dev/PROJECT/atlas/app:SHA."
  type        = string
}

variable "public" {
  description = "Allow unauthenticated access. Keep false for anything beyond a demo."
  type        = bool
  default     = false
}

variable "max_instances" {
  description = "Upper bound on instances, which caps cost."
  type        = number
  default     = 2
}

variable "redis_url" {
  description = "Optional Redis URL for the shared run cache (for example a Memorystore instance on a VPC connector). Empty means in-process cache."
  type        = string
  default     = ""
}
