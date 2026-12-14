# LogSenseAI v2 - all infrastructure in one file.
# Flow: browser -> API Gateway (GET /hello) -> Lambda (src/hello/app.py)

# 1. Which cloud + region
provider "aws" {
  region = "ap-south-1"
}

# 2. Zip the Python code in src/hello
data "archive_file" "hello_zip" {
  type        = "zip"
  source_dir  = "${path.module}/../src/hello"
  output_path = "${path.module}/hello.zip"
}

# 3. A role that lets Lambda run and write logs to CloudWatch
resource "aws_iam_role" "lambda_role" {
  name = "logsenseai-hello-role"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "lambda.amazonaws.com" }
      Action    = "sts:AssumeRole"
    }]
  })
}

resource "aws_iam_role_policy_attachment" "lambda_logs" {
  role       = aws_iam_role.lambda_role.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"
}

# 4. The Lambda function (runs lambda_handler in app.py)
resource "aws_lambda_function" "hello" {
  function_name    = "logsenseai-hello"
  role             = aws_iam_role.lambda_role.arn
  runtime          = "python3.13"
  handler          = "app.lambda_handler"
  filename         = data.archive_file.hello_zip.output_path
  source_code_hash = data.archive_file.hello_zip.output_base64sha256 # re-deploy when code changes
}

# 5. Public URL: API Gateway "quick create" builds the route + stage for us
resource "aws_apigatewayv2_api" "api" {
  name          = "logsenseai-api"
  protocol_type = "HTTP"
  route_key     = "GET /hello"
  target        = aws_lambda_function.hello.arn
}

# ...and API Gateway needs permission to call the Lambda
resource "aws_lambda_permission" "allow_api" {
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.hello.function_name
  principal     = "apigateway.amazonaws.com"
  source_arn    = "${aws_apigatewayv2_api.api.execution_arn}/*/*"
}

# 6. Print the URL after "terraform apply"
output "url" {
  value = "${aws_apigatewayv2_api.api.api_endpoint}/hello"
}
