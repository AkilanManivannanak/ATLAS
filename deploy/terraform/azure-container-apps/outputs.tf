output "url" {
  description = "Public URL of the app."
  value       = "https://${azurerm_container_app.app.ingress[0].fqdn}"
}

output "key_vault_uri" {
  description = "Add the ATLAS_DB_URL secret here, then pass its versionless ID as db_url_secret_id."
  value       = azurerm_key_vault.atlas.vault_uri
}

output "runtime_identity_client_id" {
  value = azurerm_user_assigned_identity.runtime.client_id
}
