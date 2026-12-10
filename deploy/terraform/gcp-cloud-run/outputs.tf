output "url" {
  description = "Cloud Run URL of the app."
  value       = google_cloud_run_v2_service.app.uri
}

output "image_repository" {
  description = "Push images here."
  value       = "${var.region}-docker.pkg.dev/${var.project_id}/${google_artifact_registry_repository.atlas.repository_id}"
}

output "runtime_service_account" {
  value = google_service_account.runtime.email
}
