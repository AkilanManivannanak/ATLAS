# Deploy the ATLAS-Σ app to Google Cloud Run

```bash
cd deploy/terraform/gcp-cloud-run
terraform init
terraform apply -var project_id=MY_PROJECT -var image=us-central1-docker.pkg.dev/MY_PROJECT/atlas/app:TAG
printf '%s' 'postgresql://...' | gcloud secrets versions add atlas-db-url --data-file=-
```

What it creates: the three APIs it needs, an Artifact Registry repository, a dedicated runtime service account,
one Secret Manager secret that only that account can read, and a Cloud Run service (scale to zero, at most
`max_instances`). Public access is off unless `-var public=true`.

Verified in CI with `terraform fmt -check` and `terraform validate`. Not yet applied to a real project.
