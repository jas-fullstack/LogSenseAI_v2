# LogSenseAI infrastructure.
#
#   Browser -> Amplify (React dashboard) -> /api/* -> API Gateway -> Lambda functions
#
# Every function in local.functions gets: a ZIP of its folder, an IAM role,
# a Lambda function and an API route.

provider "aws" {
  region  = "ap-southeast-2"
  profile = "logSenseProject"
}

locals {
  # key = folder name under functions/
  functions = {
    hello = {
      route   = "GET /hello"
      actions = [] # extra AWS permissions the code needs
    }
    list_log_groups = {
      route   = "GET /log-groups"
      actions = ["logs:DescribeLogGroups"]
    }
    read_application_logs = {
      route   = "GET /logs"
      actions = ["logs:FilterLogEvents"]
    }
    simulate_errors = {
      route   = "POST /simulate-errors"
      actions = []
    }
    # The knowledge-base functions (POST /save-logs, POST /ask-logs) are in knowledge.tf:
    # they need environment variables and a vector index.
  }
}

# ---------- Lambda functions ----------

# ZIP each function's folder.
data "archive_file" "zip" {
  for_each    = local.functions
  type        = "zip"
  source_dir  = "${path.module}/../functions/${each.key}"
  output_path = "${path.module}/build/${each.key}.zip"
}

# The role each function runs as. Only the Lambda service may use it.
resource "aws_iam_role" "role" {
  for_each = local.functions
  name     = "logsenseai-${replace(each.key, "_", "-")}-role"
  assume_role_policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Effect = "Allow", Principal = { Service = "lambda.amazonaws.com" }, Action = "sts:AssumeRole" }]
  })
}

# Every function may write its own logs.
resource "aws_iam_role_policy_attachment" "write_logs" {
  for_each   = local.functions
  role       = aws_iam_role.role[each.key].name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"
}

# Extra permissions, only for functions that list some actions.
resource "aws_iam_role_policy" "extra" {
  for_each = { for name, fn in local.functions : name => fn if length(fn.actions) > 0 }
  name     = replace(each.key, "_", "-")
  role     = aws_iam_role.role[each.key].id
  policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Effect = "Allow", Action = each.value.actions, Resource = "*" }]
  })
}

resource "aws_lambda_function" "fn" {
  for_each         = local.functions
  function_name    = "logsenseai-${replace(each.key, "_", "-")}"
  role             = aws_iam_role.role[each.key].arn
  runtime          = "python3.13"
  handler          = "app.lambda_handler"
  timeout          = 10
  filename         = data.archive_file.zip[each.key].output_path
  source_code_hash = data.archive_file.zip[each.key].output_base64sha256 # redeploy when code changes
}

# ---------- API Gateway ----------

resource "aws_apigatewayv2_api" "api" {
  name          = "logsenseai-api"
  protocol_type = "HTTP"
}

resource "aws_apigatewayv2_stage" "default" {
  api_id      = aws_apigatewayv2_api.api.id
  name        = "$default"
  auto_deploy = true
}

# Connect each route to its Lambda.
resource "aws_apigatewayv2_integration" "fn" {
  for_each               = local.functions
  api_id                 = aws_apigatewayv2_api.api.id
  integration_type       = "AWS_PROXY"
  integration_uri        = aws_lambda_function.fn[each.key].invoke_arn
  payload_format_version = "2.0"
}

resource "aws_apigatewayv2_route" "fn" {
  for_each  = local.functions
  api_id    = aws_apigatewayv2_api.api.id
  route_key = each.value.route
  target    = "integrations/${aws_apigatewayv2_integration.fn[each.key].id}"

  # Require a valid Cognito login token (see auth.tf).
  authorization_type = "JWT"
  authorizer_id      = aws_apigatewayv2_authorizer.cognito.id
}

# Allow the API to call each Lambda.
resource "aws_lambda_permission" "api" {
  for_each      = local.functions
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.fn[each.key].function_name
  principal     = "apigateway.amazonaws.com"
  source_arn    = "${aws_apigatewayv2_api.api.execution_arn}/*/*"
}

# ---------- Dashboard (Amplify Hosting) ----------

resource "aws_amplify_app" "dashboard" {
  name     = "logsenseai-dashboard"
  platform = "WEB"

  # Send /api/... to API Gateway, so the dashboard and API share one URL.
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

# ---------- Outputs ----------

output "api_url" {
  value = aws_apigatewayv2_api.api.api_endpoint
}

output "dashboard_app_id" {
  value = aws_amplify_app.dashboard.id
}

output "dashboard_url" {
  value = local.dashboard_url # defined in auth.tf
}
