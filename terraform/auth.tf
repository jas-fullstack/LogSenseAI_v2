# ---------- Login (Amazon Cognito) ----------
#
# Only users you create can sign in (no public sign-up). Add one with:
#   aws cognito-idp admin-create-user --user-pool-id <cognito_user_pool_id> \
#     --username you@example.com --user-attributes Name=email,Value=you@example.com Name=email_verified,Value=true
#
# Flow: dashboard -> Cognito hosted login page -> back to dashboard with a token
#       -> every /api call sends "Authorization: Bearer <token>"
#       -> API Gateway checks the token (JWT authorizer) before any Lambda runs.

data "aws_caller_identity" "me" {}

locals {
  dashboard_url = "https://main.${aws_amplify_app.dashboard.default_domain}"
  local_dev_url = "http://localhost:5173"
}

# The list of users.
resource "aws_cognito_user_pool" "users" {
  name                     = "logsenseai-users"
  username_attributes      = ["email"] # sign in with email
  auto_verified_attributes = ["email"]

  admin_create_user_config {
    allow_admin_create_user_only = true # no "Sign up" link
  }

  password_policy {
    minimum_length    = 12
    require_lowercase = true
    require_uppercase = true
    require_numbers   = true
    require_symbols   = false
  }

  account_recovery_setting {
    recovery_mechanism {
      name     = "verified_email"
      priority = 1
    }
  }
}

# Address of the hosted login page: https://<prefix>.auth.ap-southeast-2.amazoncognito.com
# The prefix must be unique in the region, so it includes the account ID.
resource "aws_cognito_user_pool_domain" "login" {
  domain       = "logsenseai-${data.aws_caller_identity.me.account_id}"
  user_pool_id = aws_cognito_user_pool.users.id
}

# The dashboard as an app that may use this user pool.
# Public client (no secret): code runs in the browser, so it uses PKCE instead.
resource "aws_cognito_user_pool_client" "dashboard" {
  name         = "logsenseai-dashboard"
  user_pool_id = aws_cognito_user_pool.users.id

  generate_secret                      = false
  allowed_oauth_flows_user_pool_client = true
  allowed_oauth_flows                  = ["code"]
  allowed_oauth_scopes                 = ["openid", "email", "profile"]
  supported_identity_providers         = ["COGNITO"]

  # Where Cognito may send the browser after sign-in / sign-out.
  callback_urls = [local.dashboard_url, local.local_dev_url]
  logout_urls   = [local.dashboard_url, local.local_dev_url]
}

# API Gateway checks every request's token against this user pool.
resource "aws_apigatewayv2_authorizer" "cognito" {
  api_id           = aws_apigatewayv2_api.api.id
  name             = "cognito"
  authorizer_type  = "JWT"
  identity_sources = ["$request.header.Authorization"]

  jwt_configuration {
    issuer   = "https://${aws_cognito_user_pool.users.endpoint}"
    audience = [aws_cognito_user_pool_client.dashboard.id]
  }
}

output "cognito_user_pool_id" {
  value = aws_cognito_user_pool.users.id
}

output "cognito_client_id" {
  value = aws_cognito_user_pool_client.dashboard.id
}

output "cognito_authority" {
  value = "https://${aws_cognito_user_pool.users.endpoint}"
}

output "cognito_domain" {
  value = "https://${aws_cognito_user_pool_domain.login.domain}.auth.ap-southeast-2.amazoncognito.com"
}
