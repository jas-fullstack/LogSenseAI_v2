# LogSenseAI v2

A web dashboard for browsing your AWS CloudWatch logs. Pick a log group, choose a time
range, filter by a pattern such as `ERROR`, and read the events. Errors and warnings are
highlighted.

```
Browser -> React dashboard (Amplify) -> /api/* -> API Gateway -> Lambda functions -> CloudWatch Logs
```

## Features

- Lists every CloudWatch log group with its size and retention, and has a search box
- Shows a log group's events from the last 15 minutes, 1 hour, 6 hours or 24 hours
- Filters events with CloudWatch filter patterns, such as `ERROR` or `"hello invoked"`
- Highlights errors, warnings and Lambda system lines (START/END/REPORT)
- Shows newest first or oldest first, and can refresh automatically every 10 seconds
- Shows up to 100, 500 or 1000 events at a time

## Tech stack

| Part      | Technology                                   |
|-----------|----------------------------------------------|
| Backend   | Python 3.13 AWS Lambda functions, boto3      |
| Login     | Amazon Cognito (hosted sign-in page)         |
| API       | Amazon API Gateway (HTTP API)                |
| Frontend  | React 19 + Vite 6                            |
| Hosting   | AWS Amplify Hosting                          |
| Infra     | Terraform (`terraform/`)                     |
| Tests     | pytest                                       |

## Project layout

```
functions/                      Python Lambda functions (one folder each)
  hello/app.py                  GET /hello       say hello
  list_log_groups/app.py        GET /log-groups  list log groups
  read_application_logs/app.py  GET /logs        read one log group's logs
frontend/                       React dashboard (Vite)
  src/App.jsx                   the dashboard UI
  src/api.js                    calls to the API
  vite.config.js                dev server; forwards /api/* to the backend
scripts/local_api.py            runs the functions locally on port 3000
terraform/main.tf               Lambdas, IAM, API Gateway, Amplify
terraform/auth.tf               Cognito login (user pool, API authorizer)
tests/                          Python tests (pytest)
```

## Prerequisites

- Python 3.13
- Node.js 18 or newer, and npm
- AWS CLI v2, with an AWS profile named `logSenseProject`
- Terraform (only needed to deploy)

The AWS region is `ap-southeast-2` (Sydney). The profile and region are set in
`terraform/main.tf` and `scripts/local_api.py`.

## First-time setup

```powershell
py -m venv .venv
.venv\Scripts\pip install -r requirements-dev.txt
cd frontend; npm install; cd ..
aws login --profile logSenseProject
```

## Run locally

Terminal 1, the backend (http://localhost:3000):
```powershell
.venv\Scripts\python scripts\local_api.py
```

Terminal 2, the frontend (http://localhost:5173):
```powershell
.\scripts\write_frontend_env.ps1   # first time, and after Cognito changes: writes frontend\.env.local
cd frontend
npm run dev
```

Open http://localhost:5173 and sign in with a Cognito user (see [Users and login](#users-and-login)).
Press Ctrl+C in each terminal to stop. The login needs the Cognito resources from
`terraform apply`. The local backend itself doesn't check logins: it only listens on your PC.

The local backend runs the same Lambda code against your **real** AWS account, so you
see real log groups.

To point the local frontend at the deployed API instead (no Terminal 1 needed):
```powershell
cd frontend
$env:API_TARGET = terraform -chdir=..\terraform output -raw api_url
npm run dev
```

## API

Every endpoint is a `GET` request that returns JSON.

| Endpoint      | Query parameters | Returns |
|---------------|------------------|---------|
| `/hello`      | `name` (optional) | `{ message }` |
| `/log-groups` | `prefix` (optional), such as `/aws/lambda` | `{ count, logGroups: [{ name, storedBytes, retentionInDays }] }` |
| `/logs`       | `log_group` (required), `minutes` (default 60), `limit` (default 100, max 1000), `filter` (CloudWatch filter pattern) | `{ logGroup, minutes, count, events: [{ timestamp, message }] }` |

Example: http://localhost:3000/logs?log_group=/aws/lambda/logsenseai-hello&minutes=15&filter=ERROR

The deployed API needs a Cognito login token: `Authorization: Bearer <access token>`. Without one it
returns HTTP 401. The local backend (port 3000) doesn't check tokens.

`/logs` returns the **earliest** `limit` events in the time range. If the limit is
reached, narrow the range to see the latest events.

## Run tests

```powershell
.venv\Scripts\python -m pytest
```

The tests mock AWS, so they need no AWS login.

## Deploy to AWS

1. Deploy the backend (Lambdas, API, Cognito login) and the Amplify app:
   ```powershell
   .\scripts\build_layer.ps1   # first time, and after changing the anthropic version
   cd terraform
   terraform init      # first time only
   terraform apply     # type yes
   cd ..
   ```

2. Deploy the frontend. Run this from the project root:
   ```powershell
   .\scripts\deploy_frontend.ps1
   ```
   It builds the dashboard, zips it, uploads it to Amplify, waits for the deployment
   to finish and prints the dashboard URL. Run it again after every frontend change.
   To use a different AWS profile: `.\scripts\deploy_frontend.ps1 -AwsProfile myProfile`.

3. Create a user (first time only), see [Users and login](#users-and-login).

## Users and login

The dashboard and the API need a sign-in through Amazon Cognito
([terraform/auth.tf](terraform/auth.tf)). There is no public sign-up: you add users yourself.

```powershell
$pool = terraform -chdir=terraform output -raw cognito_user_pool_id
aws cognito-idp admin-create-user --user-pool-id $pool --username you@example.com `
  --user-attributes Name=email,Value=you@example.com Name=email_verified,Value=true
```

The user gets an email with a temporary password and must choose a new one (at least 12
characters, with upper case, lower case and a number) at first sign-in.

- Remove a user: `aws cognito-idp admin-delete-user --user-pool-id $pool --username you@example.com`
- List users: `aws cognito-idp list-users --user-pool-id $pool --query "Users[].Username"`

How it works: the dashboard sends you to Cognito's sign-in page, which sends you back with
a token. Every `/api` request carries that token, and API Gateway rejects requests without
a valid one (HTTP 401) before any Lambda runs.

Terraform outputs:

| Output             | Meaning                              |
|--------------------|--------------------------------------|
| `api_url`          | API Gateway URL                      |
| `dashboard_app_id` | Amplify app ID (used by the deploy script) |
| `dashboard_url`    | Public URL of the dashboard          |

To delete everything from AWS: `cd terraform; terraform destroy`.

## AI log analysis

Each log line has an **Analyze with AI** button. It opens a popup that sends the line to
`POST /analyze` ([functions/analyze_logs/app.py](functions/analyze_logs/app.py),
[terraform/analyze.tf](terraform/analyze.tf)). The Lambda adds nearby log lines and, for Lambda
tracebacks, the code around the error, then asks **Claude Haiku 5.5** for a summary, root
cause, fix steps and a code fix.

### Where the API key goes

The Anthropic API key is stored in **AWS SSM Parameter Store** as an encrypted `SecureString`
named `/logsenseai/anthropic-api-key` (free). It is never in code, Git or Terraform. Only the
analysis Lambda may read it.

1. Create a key at https://console.anthropic.com (**API Keys**), after adding credit under **Billing**.
2. Store it. Run this in your own terminal; it asks for the key without showing it:
   ```powershell
   $secure = Read-Host "Paste your Anthropic API key" -AsSecureString
   $key = [System.Net.NetworkCredential]::new("", $secure).Password
   aws ssm put-parameter --name /logsenseai/anthropic-api-key --type SecureString `
     --value $key --overwrite --region ap-southeast-2 --profile logSenseProject
   Remove-Variable key, secure
   ```
3. If you **change** the key later, running Lambda instances keep the old one for a while.
   To switch right away, restart them:
   `aws lambda update-function-configuration --function-name logsenseai-analyze-logs --description "key changed" --region ap-southeast-2`

### Cost

Haiku 5.5 costs $0.10 per million input tokens and $0.50 per million output tokens. Each
request is capped at about 3,000 input tokens and 1,500 output tokens, so one analysis costs
at most about **$0.001** (about 1,000 analyses per $1). Analysing the same line again returns
the saved answer at no cost (shown as "saved answer · no AI cost"). The Lambda logs the cost
of each call: `aws logs tail /aws/lambda/logsenseai-analyze-logs --since 1h --region ap-southeast-2`.
To put a hard ceiling on spending, set a spend limit for your organization in the Anthropic Console.

## LangGraph demo (local, for learning)

[scripts/langgraph_demo.py](scripts/langgraph_demo.py) fetches a log group's recent logs,
asks Claude Haiku 5.5 on Amazon Bedrock to analyse them, and, only if it finds errors,
asks it for fixes. It runs on your machine and is not deployed.

```powershell
.venv\Scripts\python -m pip install -r requirements-langgraph.txt
$env:AWS_PROFILE = "logSenseProject"
.venv\Scripts\python scripts\langgraph_demo.py --log-group /aws/lambda/logsenseai-hello --minutes 1440
.venv\Scripts\python scripts\langgraph_demo.py --log-group /aws/lambda/logsenseai-hello --show-graph   # print the graph
```

Your AWS account must be allowed to call Amazon Bedrock models.

## Adding a new Lambda function

1. Create `functions/<name>/app.py` with a `lambda_handler(event, context)` function.
2. Add it to `local.functions` in `terraform/main.tf`, with its route and the AWS
   permissions it needs.
3. Add its route to `ROUTES` in `scripts/local_api.py`.
4. Add tests in `tests/test_<name>.py`, then run `terraform apply`.

## Troubleshooting

- **"API returned HTTP 500 without JSON. Is the API running?"**: start
  `scripts\local_api.py` in another terminal.
- **AWS credential errors**: run `aws login --profile logSenseProject` again. Old
  `AWS_ACCESS_KEY_ID` / `AWS_SECRET_ACCESS_KEY` variables override the profile, so remove them.
- **"running scripts is disabled" when activating `.venv`**: run
  `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once, or call
  `.venv\Scripts\python` directly as shown above.

## Security note

Only Cognito users you create can open the dashboard or call the API. Anyone who signs
in can read **all** log groups in the account, so add only people you trust. Run
`terraform destroy` when you no longer need the project.
