# ATLAS-Σ app on Cloud Run. Least privilege: the service runs as its own service account, which can read
# exactly one secret (the workspace database URL) and nothing else. The secret's value is added out of band
# (gcloud secrets versions add), so it never appears in Terraform state.

locals {
  services = ["run.googleapis.com", "artifactregistry.googleapis.com", "secretmanager.googleapis.com"]
}

resource "google_project_service" "apis" {
  for_each           = toset(local.services)
  service            = each.value
  disable_on_destroy = false
}

resource "google_artifact_registry_repository" "atlas" {
  location      = var.region
  repository_id = "atlas"
  format        = "DOCKER"
  description   = "ATLAS-Σ images"
  depends_on    = [google_project_service.apis]
}

resource "google_service_account" "runtime" {
  account_id   = "atlas-runtime"
  display_name = "ATLAS-Σ Cloud Run runtime"
}

resource "google_secret_manager_secret" "db_url" {
  secret_id = "atlas-db-url"

  replication {
    auto {}
  }

  depends_on = [google_project_service.apis]
}

resource "google_secret_manager_secret_iam_member" "runtime_reads_db_url" {
  secret_id = google_secret_manager_secret.db_url.id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${google_service_account.runtime.email}"
}

resource "google_cloud_run_v2_service" "app" {
  name                = "atlas-app"
  location            = var.region
  ingress             = "INGRESS_TRAFFIC_ALL"
  deletion_protection = false

  template {
    service_account = google_service_account.runtime.email

    scaling {
      min_instance_count = 0
      max_instance_count = var.max_instances
    }

    containers {
      image = var.image

      ports {
        container_port = 8501
      }

      resources {
        limits = {
          cpu    = "1"
          memory = "2Gi"
        }
      }

      env {
        name = "ATLAS_DB_URL"
        value_source {
          secret_key_ref {
            secret  = google_secret_manager_secret.db_url.secret_id
            version = "latest"
          }
        }
      }

      env {
        name  = "ATLAS_REDIS_URL"
        value = var.redis_url
      }

      startup_probe {
        http_get {
          path = "/_stcore/health"
        }
        initial_delay_seconds = 5
        period_seconds        = 5
        failure_threshold     = 24
      }
    }
  }

  depends_on = [google_secret_manager_secret_iam_member.runtime_reads_db_url]
}

resource "google_cloud_run_v2_service_iam_member" "public" {
  count    = var.public ? 1 : 0
  name     = google_cloud_run_v2_service.app.name
  location = google_cloud_run_v2_service.app.location
  role     = "roles/run.invoker"
  member   = "allUsers"
}
