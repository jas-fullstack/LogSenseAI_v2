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

# Make the functions/ folder importable.
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "functions"))
import hello.app
import list_log_groups.app
import read_application_logs.app
import analyze_logs.app
import simulate_errors.app

# Same routes as in terraform/main.tf and terraform/analyze.tf.
ROUTES = {
    "/hello": hello.app.lambda_handler,
    "/log-groups": list_log_groups.app.lambda_handler,
    "/logs": read_application_logs.app.lambda_handler,
    "/simulate-errors": simulate_errors.app.lambda_handler,  # POST in terraform/main.tf
    "/analyze": analyze_logs.app.lambda_handler,  # POST, see terraform/analyze.tf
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


print("Backend running on http://localhost:3000  (Ctrl+C to stop)")
HTTPServer(("127.0.0.1", 3000), Handler).serve_forever()
