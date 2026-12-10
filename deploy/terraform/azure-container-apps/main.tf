# ATLAS-Σ app on Azure Container Apps. The app runs as a user-assigned managed identity that can read secrets in
# one Key Vault and nothing else; no keys or passwords are stored in Terraform state.

data "azurerm_client_config" "current" {}

resource "azurerm_resource_group" "atlas" {
  name     = "${var.name}-rg"
  location = var.location
}

resource "azurerm_log_analytics_workspace" "atlas" {
  name                = "${var.name}-logs"
  location            = azurerm_resource_group.atlas.location
  resource_group_name = azurerm_resource_group.atlas.name
  sku                 = "PerGB2018"
  retention_in_days   = 30
}

resource "azurerm_user_assigned_identity" "runtime" {
  name                = "${var.name}-runtime"
  location            = azurerm_resource_group.atlas.location
  resource_group_name = azurerm_resource_group.atlas.name
}

resource "azurerm_key_vault" "atlas" {
  name                       = "${var.name}-kv-${substr(data.azurerm_client_config.current.subscription_id, 0, 6)}"
  location                   = azurerm_resource_group.atlas.location
  resource_group_name        = azurerm_resource_group.atlas.name
  tenant_id                  = data.azurerm_client_config.current.tenant_id
  sku_name                   = "standard"
  enable_rbac_authorization  = true
  purge_protection_enabled   = true
  soft_delete_retention_days = 7
}

resource "azurerm_role_assignment" "runtime_reads_secrets" {
  scope                = azurerm_key_vault.atlas.id
  role_definition_name = "Key Vault Secrets User"
  principal_id         = azurerm_user_assigned_identity.runtime.principal_id
}

resource "azurerm_container_app_environment" "atlas" {
  name                       = "${var.name}-env"
  location                   = azurerm_resource_group.atlas.location
  resource_group_name        = azurerm_resource_group.atlas.name
  log_analytics_workspace_id = azurerm_log_analytics_workspace.atlas.id
}

resource "azurerm_container_app" "app" {
  name                         = "${var.name}-app"
  container_app_environment_id = azurerm_container_app_environment.atlas.id
  resource_group_name          = azurerm_resource_group.atlas.name
  revision_mode                = "Single"

  identity {
    type         = "UserAssigned"
    identity_ids = [azurerm_user_assigned_identity.runtime.id]
  }

  dynamic "secret" {
    for_each = var.db_url_secret_id == "" ? [] : [var.db_url_secret_id]
    content {
      name                = "atlas-db-url"
      identity            = azurerm_user_assigned_identity.runtime.id
      key_vault_secret_id = secret.value
    }
  }

  template {
    min_replicas = 0
    max_replicas = var.max_replicas

    container {
      name   = "app"
      image  = var.image
      cpu    = 1
      memory = "2Gi"

      dynamic "env" {
        for_each = var.db_url_secret_id == "" ? [] : [1]
        content {
          name        = "ATLAS_DB_URL"
          secret_name = "atlas-db-url"
        }
      }

      liveness_probe {
        transport = "HTTP"
        port      = 8501
        path      = "/_stcore/health"
      }
    }
  }

  ingress {
    external_enabled = true
    target_port      = 8501

    traffic_weight {
      latest_revision = true
      percentage      = 100
    }
  }

  depends_on = [azurerm_role_assignment.runtime_reads_secrets]
}
