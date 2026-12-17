# Run the Lambda functions on your PC as a small web server.
#   python scripts/local_api.py   ->   http://localhost:3000/hello
import json
import os
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qsl, urlsplit

# Use your AWS profile (old access-key variables would override it).
os.environ.pop("AWS_ACCESS_KEY_ID", None)
os.environ.pop("AWS_SECRET_ACCESS_KEY", None)
os.environ["AWS_PROFILE"] = "logSenseProject"
os.environ["AWS_DEFAULT_REGION"] = "ap-southeast-2"

# The knowledge base: same settings as the Lambdas get from terraform/knowledge.tf.
os.environ.setdefault("VECTOR_INDEX", "saved-logs")
os.environ.setdefault("EMBEDDINGS", "words")  # embeddings in terraform/knowledge.tf
os.environ.setdefault("BEDROCK_REGION", os.environ["AWS_DEFAULT_REGION"])  # only for EMBEDDINGS=titan
if not os.environ.get("VECTOR_BUCKET"):
    # The bucket is named logsenseai-vectors-<account id> (terraform/knowledge.tf).
    import boto3
    try:
        account = boto3.client("sts").get_caller_identity()["Account"]
        os.environ["VECTOR_BUCKET"] = f"logsenseai-vectors-{account}"
    except Exception as error:  # not signed in: everything else can still start
        print(f"Note: could not find the vector bucket ({error}); /save-logs and /ask-logs will fail.")

# Make the functions/ folder importable.
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "functions"))
import hello.app
import list_log_groups.app
import read_application_logs.app
import analyze_logs.app
import simulate_errors.app
import save_logs_for_future_analysis.app
import ask_logs.app

# Same routes as in terraform/main.tf, terraform/analyze.tf and terraform/knowledge.tf.
ROUTES = {
    "/hello": hello.app.lambda_handler,
    "/log-groups": list_log_groups.app.lambda_handler,
    "/logs": read_application_logs.app.lambda_handler,
    "/simulate-errors": simulate_errors.app.lambda_handler,  # POST in terraform/main.tf
    "/analyze": analyze_logs.app.lambda_handler,  # POST, see terraform/analyze.tf
    "/save-logs": save_logs_for_future_analysis.app.lambda_handler,  # POST, see terraform/knowledge.tf
    "/ask-logs": ask_logs.app.lambda_handler,  # POST, see terraform/knowledge.tf
}


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        url = urlsplit(self.path)
        handler = ROUTES.get(url.path)

        if handler is None:
            status, body = 404, json.dumps({"error": "not found"})
        else:
            length = int(self.headers.get("Content-Length") or 0)  # request body (POST)
            event = {
                "queryStringParameters": dict(parse_qsl(url.query)) or None,
                "body": self.rfile.read(length).decode() if length else None,
            }
            try:
                response = handler(event, None)
                status, body = response["statusCode"], response["body"]
            except Exception as error:
                print("ERROR:", repr(error))
                status, body = 500, json.dumps({"error": str(error)})

        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body.encode())

    # POST is handled the same way (parameters come from the query string),
    # e.g. POST /simulate-errors?type=handled
    do_POST = do_GET


print(f"Knowledge base: vector bucket {os.environ.get('VECTOR_BUCKET', '(none)')}, "
      f"embeddings: {os.environ['EMBEDDINGS']}")
print("Backend running on http://localhost:3000  (Ctrl+C to stop)")
HTTPServer(("127.0.0.1", 3000), Handler).serve_forever()
