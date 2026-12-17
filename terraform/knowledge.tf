# ---------- Knowledge base: save log events, then ask questions about them ----------
#
#   "Save to knowledge base" (AI popup) -> POST /save-logs -> save_logs_for_future_analysis
#       log event + Claude's analysis -> vector -> stored in S3 Vectors
#   "Ask saved logs" tab                -> POST /ask-logs  -> ask_logs
#       question (+ log words from Claude) -> vector -> closest saved logs (S3 Vectors) -> Claude answers
#
# S3 Vectors is a serverless vector database: no cluster, you pay only for storage and queries
# (cents per month at this size). How text becomes a vector is set by `embeddings` below.

locals {
  # "words": vectors from the text's words, in plain Python (free, no AI service).
  # "titan": Amazon Titan Text Embeddings V2 in Bedrock (matches by meaning; needs Bedrock access,
  #          which this account doesn't have yet). Changing it makes saved events unfindable:
  #          save them again, or empty the index.
  embeddings      = "words"
  vector_index    = "saved-logs"
  embedding_model = "amazon.titan-embed-text-v2:0"
  # Region where the Lambdas call the embedding model. Normally this region; set another one
  # (such as "us-east-1") if your account may use Bedrock only there. Only the text being
  # embedded goes there; the vectors stay in this region.
  bedrock_region = data.aws_region.current.region
  embedding_arn  = "arn:aws:bedrock:${local.bedrock_region}::foundation-model/${local.embedding_model}"

  knowledge_functions = {
    save_logs_for_future_analysis = {
      route   = "POST /save-logs"
      timeout = 15
      permissions = [
        { Effect = "Allow", Action = ["bedrock:InvokeModel"], Resource = local.embedding_arn },
        { Effect = "Allow", Action = ["s3vectors:PutVectors"], Resource = aws_s3vectors_index.saved_logs.index_arn },
      ]
    }
    ask_logs = {
      route   = "POST /ask-logs"
      timeout = 29 # API Gateway gives up after 30 seconds
      permissions = [
        { Effect = "Allow", Action = ["bedrock:InvokeModel"], Resource = local.embedding_arn },
        # QueryVectors with returnMetadata or a filter also needs GetVectors
        { Effect = "Allow", Action = ["s3vectors:QueryVectors", "s3vectors:GetVectors"], Resource = aws_s3vectors_index.saved_logs.index_arn },
        # the Anthropic API key (see analyze.tf)
        {
          Effect   = "Allow"
          Action   = ["ssm:GetParameter"]
          Resource = "arn:aws:ssm:${data.aws_region.current.region}:${data.aws_caller_identity.me.account_id}:parameter${local.anthropic_key_parameter}"
        },
      ]
    }
  }
}

# 1. The vector database
resource "aws_s3vectors_vector_bucket" "logs" {
  # account ID in the name keeps it unique
  vector_bucket_name = "logsenseai-vectors-${data.aws_caller_identity.me.account_id}"
  force_destroy      = true # `terraform destroy` also deletes the saved vectors
}

resource "aws_s3vectors_index" "saved_logs" {
  vector_bucket_name = aws_s3vectors_vector_bucket.logs.vector_bucket_name
  index_name         = local.vector_index
  data_type          = "float32"
  dimension          = 1024 # Titan V2 output size, set in both functions' DIMENSIONS
  distance_metric    = "cosine"

  # Stored with each vector and returned with results, but not usable in filters
  # (filterable metadata is limited to 2 KB, these can be long).
  metadata_configuration {
    non_filterable_metadata_keys = ["message", "analysis", "logStream"]
  }
}

# 2. The functions' code
data "archive_file" "knowledge_zip" {
  for_each    = local.knowledge_functions
  type        = "zip"
  source_dir  = "${path.module}/../functions/${each.key}"
  output_path = "${path.module}/build/${each.key}.zip"
  excludes    = ["__pycache__"]
}

# 3. The roles they run as, and what they may do
resource "aws_iam_role" "knowledge" {
  for_each = local.knowledge_functions
  name     = "logsenseai-${replace(each.key, "_", "-")}-role"
  assume_role_policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Effect = "Allow", Principal = { Service = "lambda.amazonaws.com" }, Action = "sts:AssumeRole" }]
  })
}

resource "aws_iam_role_policy_attachment" "knowledge_write_logs" {
  for_each   = local.knowledge_functions
  role       = aws_iam_role.knowledge[each.key].name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"
}

resource "aws_iam_role_policy" "knowledge" {
  for_each = local.knowledge_functions
  name     = replace(each.key, "_", "-")
  role     = aws_iam_role.knowledge[each.key].id
  policy   = jsonencode({ Version = "2012-10-17", Statement = each.value.permissions })
}

# 4. The functions
resource "aws_lambda_function" "knowledge" {
  for_each         = local.knowledge_functions
  function_name    = "logsenseai-${replace(each.key, "_", "-")}"
  role             = aws_iam_role.knowledge[each.key].arn
  runtime          = "python3.13"
  handler          = "app.lambda_handler"
  timeout          = each.value.timeout
  memory_size      = 512
  filename         = data.archive_file.knowledge_zip[each.key].output_path
  source_code_hash = data.archive_file.knowledge_zip[each.key].output_base64sha256
  layers           = [aws_lambda_layer_version.anthropic.arn] # anthropic package (only ask_logs uses it)

  environment {
    variables = {
      VECTOR_BUCKET           = aws_s3vectors_vector_bucket.logs.vector_bucket_name
      VECTOR_INDEX            = aws_s3vectors_index.saved_logs.index_name
      ANTHROPIC_KEY_PARAMETER = local.anthropic_key_parameter
      EMBEDDINGS              = local.embeddings
      BEDROCK_REGION          = local.bedrock_region
    }
  }
}

# 5. API routes, login required
resource "aws_apigatewayv2_integration" "knowledge" {
  for_each               = local.knowledge_functions
  api_id                 = aws_apigatewayv2_api.api.id
  integration_type       = "AWS_PROXY"
  integration_uri        = aws_lambda_function.knowledge[each.key].invoke_arn
  payload_format_version = "2.0"
  timeout_milliseconds   = 30000
}

resource "aws_apigatewayv2_route" "knowledge" {
  for_each           = local.knowledge_functions
  api_id             = aws_apigatewayv2_api.api.id
  route_key          = each.value.route
  target             = "integrations/${aws_apigatewayv2_integration.knowledge[each.key].id}"
  authorization_type = "JWT"
  authorizer_id      = aws_apigatewayv2_authorizer.cognito.id
}

resource "aws_lambda_permission" "knowledge_api" {
  for_each      = local.knowledge_functions
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.knowledge[each.key].function_name
  principal     = "apigateway.amazonaws.com"
  source_arn    = "${aws_apigatewayv2_api.api.execution_arn}/*/*"
}

output "vector_bucket" {
  value = aws_s3vectors_vector_bucket.logs.vector_bucket_name
}
