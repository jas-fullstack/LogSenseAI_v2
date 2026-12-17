# ---------- AI log analysis: POST /analyze ----------
# Written out in full (no for_each), because this function needs things the others don't:
# a layer with the anthropic package, a longer timeout, more memory and an API key.
#
# The Anthropic API key is NOT in Terraform. You store it yourself as an encrypted SSM
# parameter (free), see README "AI log analysis":
#   /logsenseai/anthropic-api-key   (type SecureString)

data "aws_region" "current" {}

locals {
  anthropic_key_parameter = "/logsenseai/anthropic-api-key"
}

# 1. A Lambda layer = extra Python packages shared with functions.
#    scripts/build_layer.ps1 fills build/layer/python with the anthropic package.
data "archive_file" "anthropic_layer" {
  type        = "zip"
  source_dir  = "${path.module}/build/layer"
  output_path = "${path.module}/build/anthropic-layer.zip"
}

resource "aws_lambda_layer_version" "anthropic" {
  layer_name          = "logsenseai-anthropic"
  filename            = data.archive_file.anthropic_layer.output_path
  source_code_hash    = data.archive_file.anthropic_layer.output_base64sha256
  compatible_runtimes = ["python3.13"]
}

# 2. The function's code
data "archive_file" "analyze_zip" {
  type        = "zip"
  source_dir  = "${path.module}/../functions/analyze_logs"
  output_path = "${path.module}/build/analyze_logs.zip"
  excludes    = ["__pycache__"]
}

# 3. The role it runs as, and what it may do
resource "aws_iam_role" "analyze" {
  name = "logsenseai-analyze-logs-role"
  assume_role_policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Effect = "Allow", Principal = { Service = "lambda.amazonaws.com" }, Action = "sts:AssumeRole" }]
  })
}

resource "aws_iam_role_policy_attachment" "analyze_write_logs" {
  role       = aws_iam_role.analyze.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"
}

resource "aws_iam_role_policy" "analyze" {
  name = "analyze-logs"
  role = aws_iam_role.analyze.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      # read log lines around the event
      { Effect = "Allow", Action = ["logs:FilterLogEvents"], Resource = "*" },
      # download a Lambda's code, to show the AI the lines around an error
      { Effect = "Allow", Action = ["lambda:GetFunction"], Resource = "*" },
      # read the API key, and only this one parameter
      {
        Effect   = "Allow"
        Action   = ["ssm:GetParameter"]
        Resource = "arn:aws:ssm:${data.aws_region.current.region}:${data.aws_caller_identity.me.account_id}:parameter${local.anthropic_key_parameter}"
      },
    ]
  })
}

# 4. The function
resource "aws_lambda_function" "analyze" {
  function_name    = "logsenseai-analyze-logs"
  role             = aws_iam_role.analyze.arn
  runtime          = "python3.13"
  handler          = "app.lambda_handler"
  timeout          = 29  # API Gateway gives up after 30 seconds
  memory_size      = 512 # more memory = more CPU = faster start
  filename         = data.archive_file.analyze_zip.output_path
  source_code_hash = data.archive_file.analyze_zip.output_base64sha256
  layers           = [aws_lambda_layer_version.anthropic.arn]

  environment {
    variables = {
      ANTHROPIC_KEY_PARAMETER = local.anthropic_key_parameter
    }
  }
}

# 5. API route: POST /analyze -> this function, login required
resource "aws_apigatewayv2_integration" "analyze" {
  api_id                 = aws_apigatewayv2_api.api.id
  integration_type       = "AWS_PROXY"
  integration_uri        = aws_lambda_function.analyze.invoke_arn
  payload_format_version = "2.0"
  timeout_milliseconds   = 30000
}

resource "aws_apigatewayv2_route" "analyze" {
  api_id             = aws_apigatewayv2_api.api.id
  route_key          = "POST /analyze"
  target             = "integrations/${aws_apigatewayv2_integration.analyze.id}"
  authorization_type = "JWT"
  authorizer_id      = aws_apigatewayv2_authorizer.cognito.id
}

resource "aws_lambda_permission" "analyze_api" {
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.analyze.function_name
  principal     = "apigateway.amazonaws.com"
  source_arn    = "${aws_apigatewayv2_api.api.execution_arn}/*/*"
}
