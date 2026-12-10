# Deploy the ATLAS-Σ app to Azure Container Apps

```bash
cd deploy/terraform/azure-container-apps
terraform init
terraform apply -var subscription_id=SUB_ID -var image=myregistry.azurecr.io/atlas/app:TAG
az keyvault secret set --vault-name <from output key_vault_uri> --name atlas-db-url --value 'postgresql://...'
terraform apply -var subscription_id=SUB_ID -var image=... -var db_url_secret_id=https://<vault>.vault.azure.net/secrets/atlas-db-url
```

Creates a resource group, Log Analytics, a Container Apps environment, a user-assigned managed identity, an
RBAC-mode Key Vault the identity can read (and nothing else), and the app (scale to zero, at most `max_replicas`).

Verified in CI with `terraform fmt -check` and `terraform validate`. Not yet applied to a real subscription.
