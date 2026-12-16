# LogSenseAI v2

A web dashboard for your AWS CloudWatch logs, with AI help to understand errors.

- Browse every log group, filter events and spot errors (they are highlighted).
- Click **Analyze with AI** on any log line: Claude explains the error, its root cause and
  how to fix it, with a code fix when it can see the code.
- Use the **Error simulator** tab to create real errors on purpose, to try the dashboard.
- Only users you create can sign in (Amazon Cognito).

```
Browser ──> React dashboard (Amplify Hosting)
              │  sign-in: Cognito hosted login page
              └─ /api/* ──> API Gateway (checks the login token)
                              ├─ GET  /log-groups      ─> Lambda ─> CloudWatch Logs
                              ├─ GET  /logs            ─> Lambda ─> CloudWatch Logs
                              ├─ POST /simulate-errors ─> Lambda (fails on purpose)
                              └─ POST /analyze         ─> Lambda ─> CloudWatch Logs + Claude Haiku 5.5
```

## Contents

1. [Features](#features)
2. [Tech stack](#tech-stack)
3. [Project layout](#project-layout)
4. [Prerequisites](#prerequisites)
5. [Deploy your own copy (first time)](#deploy-your-own-copy-first-time)
6. [Run locally (development)](#run-locally-development)
7. [Using the dashboard](#using-the-dashboard)
8. [Users and login](#users-and-login)
9. [AI log analysis](#ai-log-analysis)
10. [API](#api)
11. [Tests](#tests)
12. [Adding a new Lambda function](#adding-a-new-lambda-function)
13. [Configuration](#configuration)
14. [Troubleshooting](#troubleshooting)
15. [Remove everything from AWS](#remove-everything-from-aws)
16. [Security](#security)

## Features

**Logs tab**
- Lists every CloudWatch log group with its size and retention, with a search box
- Shows a log group's events from the last 15 minutes, 1 hour, 6 hours or 24 hours
- Filters events with CloudWatch filter patterns, such as `ERROR` or `"hello invoked"`
- Highlights errors, warnings and Lambda system lines (START/END/REPORT)
- Newest or oldest first, up to 100/500/1000 events, optional auto-refresh every 10 seconds
- **Analyze with AI** on every line (see [AI log analysis](#ai-log-analysis))

**Error simulator tab**
- Six cards, each making the `simulate_errors` Lambda fail in a different way:
  `ZeroDivisionError` (handled), `ValueError` (unhandled crash), `ValidationError` (HTTP 400),
  `AccessDenied` (missing IAM permission), `Task timed out`, and a warning
- The errors land in `/aws/lambda/logsenseai-simulate-errors`, ready to analyse

## Tech stack

| Part      | Technology                                            |
|-----------|-------------------------------------------------------|
| Backend   | Python 3.13 AWS Lambda functions, boto3               |
| AI        | Claude Haiku 5.5 through the Anthropic API (`anthropic` Python SDK) |
| Login     | Amazon Cognito (hosted sign-in page, JWT authorizer)  |
| API       | Amazon API Gateway (HTTP API)                         |
| Frontend  | React 19 + Vite 6, `react-oidc-context` for sign-in   |
| Hosting   | AWS Amplify Hosting                                   |
| Infra     | Terraform                                             |
| Tests     | pytest                                                |

## Project layout

```
functions/                       Python Lambda functions (one folder each, entry point app.lambda_handler)
  hello/                         GET  /hello            say hello
  list_log_groups/               GET  /log-groups       list log groups
  read_application_logs/         GET  /logs             read one log group's events
  simulate_errors/               POST /simulate-errors  fail on purpose (error simulator)
  analyze_logs/                  POST /analyze          AI analysis of one log event
frontend/                        React dashboard (Vite)
  src/main.jsx                   sign-in setup (Cognito)
  src/App.jsx                    the dashboard UI (tabs, log viewer, simulator, AI popup)
  src/api.js                     calls to the API
  vite.config.js                 dev server; forwards /api/* to the backend
scripts/
  local_api.py                   runs the Lambda functions on your PC (port 3000)
  write_frontend_env.ps1         writes frontend/.env.local (Cognito settings) for local dev
  build_layer.ps1                downloads the anthropic package for Lambda (a "layer")
  deploy_frontend.ps1            builds the dashboard and deploys it to Amplify
terraform/
  main.tf                        the simple Lambdas (one list: local.functions), IAM, API Gateway, Amplify
  auth.tf                        Cognito user pool, sign-in page, API login check
  analyze.tf                     the AI analysis Lambda, its layer and route
  se.tf                          an S3 bucket for images (not used by the app yet)
tests/                           pytest tests (AWS and Claude are mocked)
requirements-dev.txt             Python packages for tests and local runs
```

## Prerequisites

| Tool / account | Version tested | Needed for |
|---|---|---|
| Python | 3.13 or newer (tested 3.14; Lambda runs 3.13) | tests, local backend, building the layer |
| Node.js + npm | 20 | the dashboard |
| AWS CLI v2 | 2.36 | signing in to AWS, a few commands below |
| Terraform | 1.16 | deploying to AWS |
| An AWS account | | everything runs there |
| An Anthropic account with credit | | only for **Analyze with AI** ([console.anthropic.com](https://console.anthropic.com)) |

**AWS profile:** the project uses an AWS CLI profile named **`logSenseProject`** in region
**`ap-southeast-2`** (Sydney). Create it with any sign-in method, for example:

```powershell
aws login --profile logSenseProject      # or: aws configure sso --profile logSenseProject
```

To use a different profile name or region, see [Configuration](#configuration).

Commands below are for **PowerShell on Windows**, run from the project root.

## Deploy your own copy (first time)

Do these steps in order. The login (Cognito) is part of the deployment, so you need it even
to run the dashboard locally.

**1. Install the dependencies**
```powershell
py -m venv .venv
.venv\Scripts\pip install -r requirements-dev.txt
cd frontend; npm install; cd ..
```

**2. Sign in to AWS**
```powershell
aws login --profile logSenseProject
```

**3. Build the layer** (the `anthropic` package for the AI Lambda, about 23 MB, saved under
`terraform/build/`, which is not in Git)
```powershell
.\scripts\build_layer.ps1
```

**4. Create the AWS resources** (Lambdas, API, Cognito, Amplify app)
```powershell
terraform -chdir=terraform init
terraform -chdir=terraform apply      # review the plan, type yes
```

**5. Create your user** (you will get an email with a temporary password)
```powershell
$pool = terraform -chdir=terraform output -raw cognito_user_pool_id
aws cognito-idp admin-create-user --user-pool-id $pool --username you@example.com `
  --user-attributes Name=email,Value=you@example.com Name=email_verified,Value=true `
  --region ap-southeast-2 --profile logSenseProject
```

**6. Deploy the dashboard**
```powershell
.\scripts\deploy_frontend.ps1
```
It prints the dashboard URL. Open it, sign in, and choose a new password.

**7. (Optional) Turn on Analyze with AI:** store your Anthropic API key, see
[Where the API key goes](#where-the-api-key-goes).

After this, redeploy with:
- backend changes (Lambda code, Terraform): `terraform -chdir=terraform apply`
- dashboard changes: `.\scripts\deploy_frontend.ps1`

## Run locally (development)

You need steps 1–5 of the deployment first (the sign-in uses the deployed Cognito).

**Option A: local backend.** The Lambda code runs on your PC, against your real AWS account.

Terminal 1, the backend (http://localhost:3000):
```powershell
.venv\Scripts\python scripts\local_api.py
```

Terminal 2, the dashboard (http://localhost:5173):
```powershell
.\scripts\write_frontend_env.ps1      # first time: writes frontend\.env.local
cd frontend
npm run dev
```

Open http://localhost:5173 and sign in. Press Ctrl+C in each terminal to stop.
Restart `local_api.py` after changing Python code.

Differences from AWS when using the local backend:
- It runs with **your** AWS login, not the Lambdas' limited roles. So the `AccessDenied`
  simulator card succeeds locally, and the timeout card doesn't time out.
- Errors from the simulator print in Terminal 1; they **don't** reach CloudWatch.
- The local backend doesn't check login tokens (it only listens on your PC).

**Option B: deployed backend.** Only the dashboard runs on your PC; API calls go to AWS.
Use this to see simulator errors in CloudWatch:
```powershell
cd frontend
$env:API_TARGET = terraform -chdir=..\terraform output -raw api_url
npm run dev
```

## Using the dashboard

1. **Logs tab:** pick a log group on the left (↻ reloads the list), choose a time range,
   and type a filter pattern if you like. Error lines are red, warnings yellow.
2. **Error simulator tab:** click **Generate error** on a card. Its result appears on the
   card; the log group `/aws/lambda/logsenseai-simulate-errors` appears in the sidebar within
   about 10 seconds. Click **View its logs →**.
3. **Analyze with AI:** hover a log line and click **Analyze with AI**. A popup shows the
   summary, severity, root cause, fix steps, a suggested code fix and the source code the AI
   looked at. Close it with ✕, Escape or a click outside.

## Users and login

The dashboard and the API need a sign-in through Amazon Cognito
([terraform/auth.tf](terraform/auth.tf)). There is **no public sign-up**: you add users.

```powershell
$pool = terraform -chdir=terraform output -raw cognito_user_pool_id
# add
aws cognito-idp admin-create-user --user-pool-id $pool --username someone@example.com `
  --user-attributes Name=email,Value=someone@example.com Name=email_verified,Value=true
# list
aws cognito-idp list-users --user-pool-id $pool --query "Users[].Username"
# remove
aws cognito-idp admin-delete-user --user-pool-id $pool --username someone@example.com
# set a password directly (instead of the emailed temporary one)
aws cognito-idp admin-set-user-password --user-pool-id $pool --username someone@example.com `
  --password "AtLeast12Chars" --permanent
```
(Add `--region ap-southeast-2 --profile logSenseProject` if your shell has no default.)

Passwords need at least 12 characters, with upper case, lower case and a number. The
temporary password email comes from `no-reply@verificationemail.com`; check spam.

How it works: the dashboard sends you to Cognito's sign-in page, which sends you back with a
token. Every `/api` request carries it, and API Gateway rejects requests without a valid one
(HTTP 401) before any Lambda runs.

## AI log analysis

**Analyze with AI** sends one log line to `POST /analyze`
([functions/analyze_logs/app.py](functions/analyze_logs/app.py),
[terraform/analyze.tf](terraform/analyze.tf)). The Lambda:

1. reads the log lines from one minute before to one minute after the event,
2. for Lambda logs with a Python traceback, downloads that Lambda's deployed code and takes
   the lines around the error,
3. hides e-mail addresses, IP addresses and secret-looking strings,
4. asks **Claude Haiku 5.5** for a JSON answer: summary, severity, error type, root cause,
   fix steps and code fix.

### Where the API key goes

The Anthropic API key is stored in **AWS SSM Parameter Store** as an encrypted
`SecureString` named **`/logsenseai/anthropic-api-key`** (free). It is never in code, Git or
Terraform, and only the analysis Lambda may read it.

1. At https://console.anthropic.com add credit under **Billing**, then create a key under **API Keys**.
2. Store it. Run this in your own terminal; it asks for the key without showing it or
   saving it in your command history:
   ```powershell
   $secure = Read-Host "Paste your Anthropic API key" -AsSecureString
   $key = [System.Net.NetworkCredential]::new("", $secure).Password
   aws ssm put-parameter --name /logsenseai/anthropic-api-key --type SecureString `
     --value $key --overwrite --region ap-southeast-2 --profile logSenseProject
   Remove-Variable key, secure
   ```
3. Check it's there (doesn't show the key):
   ```powershell
   aws ssm describe-parameters --region ap-southeast-2 --profile logSenseProject `
     --parameter-filters "Key=Name,Values=/logsenseai/anthropic-api-key" --query "Parameters[].Name"
   ```
4. If you **change** the key later, restart the function so it stops using the old one:
   ```powershell
   aws lambda update-function-configuration --function-name logsenseai-analyze-logs `
     --description "key changed" --region ap-southeast-2 --profile logSenseProject
   ```

Without a key, the popup says "The Anthropic API key is not set up yet"; the rest of the
dashboard works normally.

### Cost

Claude Haiku 5.5 costs $0.10 per million input tokens and $0.50 per million output tokens.
Each request is capped at about 3,000 input tokens and 1,500 output tokens (effort `low`), so:

| | Cost per analysis | Analyses per $5 |
|---|---|---|
| Worst case (every cap reached) | about $0.0011 | about 4,500 |
| Typical log line | about $0.0005–0.0007 | about 7,000–10,000 |

Analysing the same line again returns the saved answer for free ("saved answer · no AI cost").
The Lambda logs each call's tokens and cost:
```powershell
aws logs filter-log-events --log-group-name /aws/lambda/logsenseai-analyze-logs --filter-pattern '"cost="' `
  --region ap-southeast-2 --profile logSenseProject --query "events[].message" --output text
```
For a hard ceiling, set a spend limit in the Anthropic Console.

## API

All endpoints return JSON. The **deployed** API needs a login token
(`Authorization: Bearer <access token>`) and returns HTTP 401 without one. The local
backend (port 3000) doesn't check tokens.

| Endpoint | Input | Returns |
|---|---|---|
| `GET /hello` | `name` (optional) | `{ message }` |
| `GET /log-groups` | `prefix` (optional), such as `/aws/lambda` | `{ count, logGroups: [{ name, storedBytes, retentionInDays }] }` |
| `GET /logs` | `log_group` (required), `minutes` (default 60), `limit` (default 100, max 1000), `filter` (CloudWatch filter pattern) | `{ logGroup, minutes, count, events: [{ timestamp, message }] }` |
| `POST /simulate-errors` | `type` in the query string: `handled`, `unhandled`, `validation`, `permission`, `timeout`, `warning`. No type: lists the types | the simulated response or error |
| `POST /analyze` | JSON body `{ logGroup, timestamp, message }` | `{ summary, severity, errorType, rootCause, solution: [...], codeFix, codeSnippet, cached }` |

Examples against the local backend:
```powershell
curl.exe "http://localhost:3000/logs?log_group=/aws/lambda/logsenseai-hello&minutes=15&filter=ERROR"
curl.exe -X POST "http://localhost:3000/simulate-errors?type=validation"
```

`/logs` returns the **earliest** `limit` events in the time range. If the limit is reached,
narrow the range to see the latest events.

## Tests

```powershell
.venv\Scripts\python -m pytest
```

The tests mock AWS and Claude, so they need no login, no key and cost nothing.

## Adding a new Lambda function

**Simple function** (default settings, a few AWS permissions):
1. Create `functions/<name>/app.py` with a `lambda_handler(event, context)` function.
2. Add an entry to `local.functions` in [terraform/main.tf](terraform/main.tf):
   ```hcl
   my_function = {
     route   = "GET /my-route"
     actions = ["logs:DescribeLogGroups"]   # AWS permissions it needs, or []
   }
   ```
   The key must match the folder name. Terraform then creates its role, the function and
   the login-protected route.
3. Add the route to `ROUTES` in `scripts/local_api.py`.
4. Add tests in `tests/test_<name>.py`, run `pytest`, then `terraform -chdir=terraform apply`.

**Function with special needs** (extra packages, longer timeout, secrets): give it its own
Terraform file, like [terraform/analyze.tf](terraform/analyze.tf).

## Configuration

| Setting | Where |
|---|---|
| AWS profile `logSenseProject` | `terraform/main.tf` (provider), `scripts/local_api.py`, `scripts/deploy_frontend.ps1` (`-AwsProfile` option) |
| Region `ap-southeast-2` | `terraform/main.tf`, `terraform/auth.tf` (`cognito_domain` output), `scripts/local_api.py`, and the commands in this README |
| AI model and cost caps | top of `functions/analyze_logs/app.py` (`MODEL`, `MAX_OUTPUT_TOKENS`, `MAX_PROMPT_CHARS`) |
| API key parameter name | `terraform/analyze.tf` (`anthropic_key_parameter`) |
| Allowed sign-in return URLs | `terraform/auth.tf` (dashboard URL and `http://localhost:5173`) |

## Troubleshooting

| Problem | Fix |
|---|---|
| AWS errors such as "session has expired" or "No valid credential sources" | `aws login --profile logSenseProject`. Old `AWS_ACCESS_KEY_ID` / `AWS_SECRET_ACCESS_KEY` variables override the profile, so remove them |
| Dashboard: "Login is not configured" | Run `.\scripts\write_frontend_env.ps1` (after `terraform apply`), then restart `npm run dev` |
| Dashboard: "Your session has expired" | Sign out and sign in again |
| "API returned HTTP 500/501 without JSON" locally | Start, or restart, `scripts\local_api.py` |
| Simulator errors don't appear in CloudWatch | You're using the local backend; use [Option B](#run-locally-development) or the deployed dashboard |
| A new log group isn't in the sidebar | It appears after the function's first run; wait about 10 seconds and click ↻ |
| AI popup: "API key is not set up yet" / "rejected the API key" | See [Where the API key goes](#where-the-api-key-goes) |
| `terraform plan`: "no such file or directory ... build/layer" | Run `.\scripts\build_layer.ps1` first |
| `terraform apply`: S3 bucket name not available | Bucket names are global; `se.tf` uses `bucket_prefix` so this shouldn't happen. If you changed it, pick a unique name |
| "running scripts is disabled" | `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once |
| More detail on a Lambda | `aws logs tail /aws/lambda/<function-name> --since 15m --region ap-southeast-2 --profile logSenseProject` |

## Remove everything from AWS

```powershell
terraform -chdir=terraform destroy
aws ssm delete-parameter --name /logsenseai/anthropic-api-key --region ap-southeast-2 --profile logSenseProject
```
The API key parameter isn't managed by Terraform, so delete it separately. CloudWatch log
groups created by the Lambdas also stay; delete them in the CloudWatch console if you like.

## Security

- Only Cognito users you create can open the dashboard or call the API.
- Anyone who signs in can read **all** log groups in the account, so add only people you trust.
- **Analyze with AI** sends the log line, nearby log lines and nearby source code to the
  Anthropic API. E-mail addresses, IP addresses and secret-looking strings are masked first,
  but don't analyse logs that may contain other sensitive data.
- Each Lambda has its own IAM role with only the permissions it needs.
- Never commit API keys or `.env` files; `.gitignore` already excludes `frontend/.env.local`
  and Terraform state.
