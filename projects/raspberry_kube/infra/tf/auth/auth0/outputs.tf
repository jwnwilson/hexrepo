# Every folder beside this one has exactly this output: for each login, its settings
output "logins" {
  sensitive = true
  value = {
    for key, client in auth0_client.app : key => {
      domain        = data.auth0_tenant.current.domain
      client_id     = client.client_id
      client_secret = data.auth0_client.app[key].client_secret
    }
  }
}
