# =====================================================================
#  LogSenseAI infrastructure - EASY-TO-READ VERSION (for learning)
# =====================================================================
#
#  This builds exactly the same things as terraform/main.tf, but with
#  no loops: every function is written out in full, so you can read it
#  top to bottom.
#
#  !! Read it, don't apply it. !!
#  terraform/main.tf already created these resources with these same
#  names, so applying this file too would fail with "already exists".
#  Keep using terraform/main.tf for real deployments.
#
#  What gets built:
#
#    Browser -> Amplify (React dashboard)
#            -> /api/*  -> API Gateway
#                           GET /hello       -> Lambda "hello"
#                           GET /log-groups  -> Lambda "list_log_groups"
#                           GET /logs        -> Lambda "read_application_logs"
#
#  Every Lambda needs 5 things:
#    1. a ZIP of its code
#    2. an IAM role        (the identity the code runs as)
#    3. permissions        (what that identity may do)
#    4. the function itself
#    5. an API route       (+ permission for API Gateway to call it)
# =====================================================================


# ---------------------------------------------------------------------
# Which AWS account and region to use
# ---------------------------------------------------------------------
provider "aws" {
  region  = "ap-southeast-2"  # Sydney
  profile = "logSenseProject" # the profile from `aws login --profile logSenseProject`
}


# ---------------------------------------------------------------------
# Shared pieces, written once and used by all three functions
# ---------------------------------------------------------------------

# "Only the Lambda service may use this role." Every Lambda role needs this.
locals {
  lambda_can_use_this_role = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "lambda.amazonaws.com" }
      Action    = "sts:AssumeRole"
    }]
  })

  # AWS-managed policy that lets a function WRITE its own logs
  # (logs:CreateLogGroup, logs:CreateLogStream, logs:PutLogEvents).
  write_own_logs_policy = "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"
}

# The HTTP API. Each function adds a route to it further down.
resource "aws_apigatewayv2_api" "api" {
  name          = "logsenseai-api"
  protocol_type = "HTTP"
}

# "$default" stage = the API is live at its base URL; changes go live automatically.
resource "aws_apigatewayv2_stage" "default" {
  api_id      = aws_apigatewayv2_api.api.id
  name        = "$default"
  auto_deploy = true
}


# =====================================================================
# FUNCTION 1: hello   ->   GET /hello
# Needs no AWS permissions beyond writing its own logs.
# =====================================================================

# 1. ZIP the code in functions/hello/
data "archive_file" "hello_zip" {
  type        = "zip"
  source_dir  = "${path.module}/../functions/hello"
  output_path = "${path.module}/build/hello.zip"
}

# 2. The role the function runs as
resource "aws_iam_role" "hello_role" {
  name               = "logsenseai-hello-role"
  assume_role_policy = local.lambda_can_use_this_role
}

# 3. Permissions: write its own logs (nothing else)
resource "aws_iam_role_policy_attachment" "hello_write_logs" {
  role       = aws_iam_role.hello_role.name
  policy_arn = local.write_own_logs_policy
}

# 4. The function
resource "aws_lambda_function" "hello" {
  function_name    = "logsenseai-hello"
  role             = aws_iam_role.hello_role.arn
  runtime          = "python3.13"
  handler          = "app.lambda_handler" # file app.py, function lambda_handler
  timeout          = 10                   # seconds
  filename         = data.archive_file.hello_zip.output_path
  source_code_hash = data.archive_file.hello_zip.output_base64sha256 # redeploy when code changes
}

# 5. API route: GET /hello -> this function
resource "aws_apigatewayv2_integration" "hello" {
  api_id                 = aws_apigatewayv2_api.api.id
  integration_type       = "AWS_PROXY" # pass the whole HTTP request to the Lambda
  integration_uri        = aws_lambda_function.hello.invoke_arn
  payload_format_version = "2.0"
}

resource "aws_apigatewayv2_route" "hello" {
  api_id    = aws_apigatewayv2_api.api.id
  route_key = "GET /hello"
  target    = "integrations/${aws_apigatewayv2_integration.hello.id}"

  # Require a valid Cognito login token (see the LOGIN section below)
  authorization_type = "JWT"
  authorizer_id      = aws_apigatewayv2_authorizer.cognito.id
}

# Let API Gateway call this function
resource "aws_lambda_permission" "hello_api" {
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.hello.function_name
  principal     = "apigateway.amazonaws.com"
  source_arn    = "${aws_apigatewayv2_api.api.execution_arn}/*/*"
}


# =====================================================================
# FUNCTION 2: list_log_groups   ->   GET /log-groups
# Extra permission: logs:DescribeLogGroups (list log group names)
# =====================================================================

# 1. ZIP
data "archive_file" "list_log_groups_zip" {
  type        = "zip"
  source_dir  = "${path.module}/../functions/list_log_groups"
  output_path = "${path.module}/build/list_log_groups.zip"
}

# 2. Role
resource "aws_iam_role" "list_log_groups_role" {
  name               = "logsenseai-list-log-groups-role"
  assume_role_policy = local.lambda_can_use_this_role
}

# 3a. Permissions: write its own logs
resource "aws_iam_role_policy_attachment" "list_log_groups_write_logs" {
  role       = aws_iam_role.list_log_groups_role.name
  policy_arn = local.write_own_logs_policy
}

# 3b. Permissions: LIST CloudWatch log groups
resource "aws_iam_role_policy" "list_log_groups_extra" {
  name = "list-log-groups"
  role = aws_iam_role.list_log_groups_role.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = ["logs:DescribeLogGroups"]
      Resource = "*" # all log groups in this account and region
    }]
  })
}

# 4. Function
resource "aws_lambda_function" "list_log_groups" {
  function_name    = "logsenseai-list-log-groups"
  role             = aws_iam_role.list_log_groups_role.arn
  runtime          = "python3.13"
  handler          = "app.lambda_handler"
  timeout          = 10
  filename         = data.archive_file.list_log_groups_zip.output_path
  source_code_hash = data.archive_file.list_log_groups_zip.output_base64sha256
}

# 5. API route: GET /log-groups -> this function
resource "aws_apigatewayv2_integration" "list_log_groups" {
  api_id                 = aws_apigatewayv2_api.api.id
  integration_type       = "AWS_PROXY"
  integration_uri        = aws_lambda_function.list_log_groups.invoke_arn
  payload_format_version = "2.0"
}

resource "aws_apigatewayv2_route" "list_log_groups" {
  api_id    = aws_apigatewayv2_api.api.id
  route_key = "GET /log-groups"
  target    = "integrations/${aws_apigatewayv2_integration.list_log_groups.id}"

  # Require a valid Cognito login token (see the LOGIN section below)
  authorization_type = "JWT"
  authorizer_id      = aws_apigatewayv2_authorizer.cognito.id
}

resource "aws_lambda_permission" "list_log_groups_api" {
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.list_log_groups.function_name
  principal     = "apigateway.amazonaws.com"
  source_arn    = "${aws_apigatewayv2_api.api.execution_arn}/*/*"
}


# =====================================================================
# FUNCTION 3: read_application_logs   ->   GET /logs
# Extra permission: logs:FilterLogEvents (READ log lines)
# =====================================================================

# 1. ZIP
data "archive_file" "read_application_logs_zip" {
  type        = "zip"
  source_dir  = "${path.module}/../functions/read_application_logs"
  output_path = "${path.module}/build/read_application_logs.zip"
}

# 2. Role
resource "aws_iam_role" "read_application_logs_role" {
  name               = "logsenseai-read-application-logs-role"
  assume_role_policy = local.lambda_can_use_this_role
}

# 3a. Permissions: write its own logs
resource "aws_iam_role_policy_attachment" "read_application_logs_write_logs" {
  role       = aws_iam_role.read_application_logs_role.name
  policy_arn = local.write_own_logs_policy
}

# 3b. Permissions: READ log lines from CloudWatch
resource "aws_iam_role_policy" "read_application_logs_extra" {
  name = "read-application-logs"
  role = aws_iam_role.read_application_logs_role.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = ["logs:FilterLogEvents"]
      Resource = "*"
    }]
  })
}

# 4. Function
resource "aws_lambda_function" "read_application_logs" {
  function_name    = "logsenseai-read-application-logs"
  role             = aws_iam_role.read_application_logs_role.arn
  runtime          = "python3.13"
  handler          = "app.lambda_handler"
  timeout          = 10
  filename         = data.archive_file.read_application_logs_zip.output_path
  source_code_hash = data.archive_file.read_application_logs_zip.output_base64sha256
}

# 5. API route: GET /logs -> this function
resource "aws_apigatewayv2_integration" "read_application_logs" {
  api_id                 = aws_apigatewayv2_api.api.id
  integration_type       = "AWS_PROXY"
  integration_uri        = aws_lambda_function.read_application_logs.invoke_arn
  payload_format_version = "2.0"
}

resource "aws_apigatewayv2_route" "read_application_logs" {
  api_id    = aws_apigatewayv2_api.api.id
  route_key = "GET /logs"
  target    = "integrations/${aws_apigatewayv2_integration.read_application_logs.id}"

  # Require a valid Cognito login token (see the LOGIN section below)
  authorization_type = "JWT"
  authorizer_id      = aws_apigatewayv2_authorizer.cognito.id
}

resource "aws_lambda_permission" "read_application_logs_api" {
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.read_application_logs.function_name
  principal     = "apigateway.amazonaws.com"
  source_arn    = "${aws_apigatewayv2_api.api.execution_arn}/*/*"
}


# =====================================================================
# DASHBOARD: Amplify Hosting serves the React app
# =====================================================================

resource "aws_amplify_app" "dashboard" {
  name     = "logsenseai-dashboard"
  platform = "WEB"

  # Forward /api/... to API Gateway, so the dashboard and the API share one URL
  # (e.g. /api/logs -> <api>/logs). No CORS setup needed.
  custom_rule {
    source = "/api/<*>"
    target = "${aws_apigatewayv2_api.api.api_endpoint}/<*>"
    status = "200"
  }
}

resource "aws_amplify_branch" "main" {
  app_id      = aws_amplify_app.dashboard.id
  branch_name = "main"
  stage       = "PRODUCTION"
}


# =====================================================================
# LOGIN: Amazon Cognito
#
#   dashboard -> Cognito login page -> back to dashboard with a token
#   -> each /api call sends "Authorization: Bearer <token>"
#   -> API Gateway checks the token BEFORE any Lambda runs
# =====================================================================

data "aws_caller_identity" "me" {} # your account ID, used for a unique domain

# The list of users. Only an admin can add users (no "Sign up" link).
resource "aws_cognito_user_pool" "users" {
  name                     = "logsenseai-users"
  username_attributes      = ["email"]
  auto_verified_attributes = ["email"]

  admin_create_user_config {
    allow_admin_create_user_only = true
  }

  password_policy {
    minimum_length    = 12
    require_lowercase = true
    require_uppercase = true
    require_numbers   = true
    require_symbols   = false
  }
}

# The hosted login page: https://logsenseai-<account id>.auth.ap-southeast-2.amazoncognito.com
resource "aws_cognito_user_pool_domain" "login" {
  domain       = "logsenseai-${data.aws_caller_identity.me.account_id}"
  user_pool_id = aws_cognito_user_pool.users.id
}

# The dashboard, registered as an app that may sign users in.
resource "aws_cognito_user_pool_client" "dashboard" {
  name         = "logsenseai-dashboard"
  user_pool_id = aws_cognito_user_pool.users.id

  generate_secret                      = false # browser apps can't keep secrets
  allowed_oauth_flows_user_pool_client = true
  allowed_oauth_flows                  = ["code"]
  allowed_oauth_scopes                 = ["openid", "email", "profile"]
  supported_identity_providers         = ["COGNITO"]

  # Where Cognito may send the browser back to
  callback_urls = ["https://main.${aws_amplify_app.dashboard.default_domain}", "http://localhost:5173"]
  logout_urls   = ["https://main.${aws_amplify_app.dashboard.default_domain}", "http://localhost:5173"]
}

# The "guard" in front of every API route (used by the 3 routes above)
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


# =====================================================================
# OUTPUTS: values printed after apply (read with `terraform output`)
# =====================================================================

output "api_url" {
  value = aws_apigatewayv2_api.api.api_endpoint
}

output "dashboard_app_id" {
  value = aws_amplify_app.dashboard.id # used by scripts/deploy_frontend.ps1
}

output "dashboard_url" {
  value = "https://main.${aws_amplify_app.dashboard.default_domain}"
}
