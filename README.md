# LogSenseAI v2

A web dashboard for your AWS CloudWatch logs, with AI help to understand errors.

- Browse every log group, filter events and spot errors (they are highlighted).
- Click **Analyze with AI** on any log line: Claude explains the error, its root cause and
  how to fix it, with a code fix when it can see the code.
- Click **Save to knowledge base** in the AI popup to keep an event and its analysis, then
  ask questions about everything you saved in plain language in the **Ask saved logs** tab.
- Use the **Error simulator** tab to create real errors on purpose, to try the dashboard.
- Only users you create can sign in (Amazon Cognito).

```
Browser ──> React dashboard (Amplify Hosting)
              │  sign-in: Cognito hosted login page
              └─ /api/* ──> API Gateway (checks the login token)
                              ├─ GET  /log-groups      ─> Lambda ─> CloudWatch Logs
                              ├─ GET  /logs            ─> Lambda ─> CloudWatch Logs
                              ├─ POST /simulate-errors ─> Lambda (fails on purpose)
                              ├─ POST /analyze         ─> Lambda ─> CloudWatch Logs + Claude Haiku 5.5
                              ├─ POST /save-logs       ─> Lambda ─> S3 Vectors
                              └─ POST /ask-logs        ─> Lambda ─> Claude Haiku 5.5 + S3 Vectors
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
10. [Knowledge base: save logs and ask questions](#knowledge-base-save-logs-and-ask-questions)
11. [API](#api)
12. [Tests](#tests)
13. [Adding a new Lambda function](#adding-a-new-lambda-function)
14. [Configuration](#configuration)
15. [Troubleshooting](#troubleshooting)
16. [Remove everything from AWS](#remove-everything-from-aws)
17. [Security](#security)

## Features

**Logs tab**
- Lists every CloudWatch log group with its size and retention, with a search box
- Shows a log group's events from the last 15 minutes, 1 hour, 6 hours or 24 hours
- Filters events with CloudWatch filter patterns, such as `ERROR` or `"hello invoked"`
- Highlights errors, warnings and Lambda system lines (START/END/REPORT)
- Newest or oldest first, up to 100/500/1000 events, optional auto-refresh every 10 seconds
- **Analyze with AI** on every line (see [AI log analysis](#ai-log-analysis)), and
  **Save to knowledge base** from the AI popup

**Error simulator tab**
- Six cards, each making the `simulate_errors` Lambda fail in a different way:
  `ZeroDivisionError` (handled), `ValueError` (unhandled crash), `ValidationError` (HTTP 400),
  `AccessDenied` (missing IAM permission), `Task timed out`, and a warning
- The errors land in `/aws/lambda/logsenseai-simulate-errors`, ready to analyse

**Ask saved logs tab**
- Ask a question in plain language, such as "Why did the order average fail?"
- Finds the saved events closest in meaning (not exact words), optionally in one log group only
- Claude answers from those events and cites them as [1], [2], …; the events are listed below
  the answer with their saved analysis (see [Knowledge base](#knowledge-base-save-logs-and-ask-questions))

## Tech stack

| Part      | Technology                                            |
|-----------|-------------------------------------------------------|
| Backend   | Python 3.13 AWS Lambda functions, boto3               |
| AI        | Claude Haiku 5.5 through the Anthropic API (`anthropic` Python SDK) |
| Search    | Amazon S3 Vectors (vectors made in Python; optional Amazon Titan in Bedrock) |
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
  save_logs_for_future_analysis/ POST /save-logs        save a log event to the knowledge base
  ask_logs/                      POST /ask-logs         answer a question from the saved log events
frontend/                        React dashboard (Vite)
  src/main.jsx                   sign-in setup (Cognito)
  src/App.jsx                    the dashboard UI (tabs, log viewer, simulator, AI popup, ask saved logs)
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
  knowledge.tf                   the knowledge base: S3 Vectors bucket and index, save/ask Lambdas and routes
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

**4. Create the AWS resources** (Lambdas, API, Cognito, Amplify app, vector bucket)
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

**7. (Optional) Turn on Analyze with AI and Ask saved logs:** store your Anthropic API key, see
[Where the API key goes](#where-the-api-key-goes). Saving to the knowledge base doesn't need
the key (see [Knowledge base](#knowledge-base-save-logs-and-ask-questions)).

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
`local_api.py` finds the vector bucket by itself (`logsenseai-vectors-<account id>`) and prints
it when it starts; set `$env:VECTOR_BUCKET` only to use a different one.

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
4. **Save to knowledge base:** at the bottom of the AI popup. It saves the log event with the
   AI's analysis (or the event alone, if the analysis failed). Saving the same event twice
   keeps one copy.
5. **Ask saved logs tab:** type a question and press Enter (Shift+Enter for a new line), or
   click an example. Pick a log group to search only that group. The answer cites the saved
   events as [1], [2], …, listed under it with a match score and their saved analysis.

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

## Knowledge base: save logs and ask questions

Saved log events go into a vector database (**Amazon S3 Vectors**), and **Claude** answers
questions about them. Everything is in [terraform/knowledge.tf](terraform/knowledge.tf).

S3 Vectors stores and searches *vectors* (lists of numbers), so text has to become numbers
first. Anthropic has no embedding model, and Amazon's (Titan, in Bedrock) is blocked for this
account, so by default the vectors are made in plain Python from the text's **words**
(`word_vector` in both functions, `embeddings = "words"` in `knowledge.tf`). Claude supplies
the meaning:
- when saving, Claude's analysis (summary, error type, root cause, fix) is saved with the event,
  so the event carries far more searchable words than the log line alone;
- when asking, Claude first turns the question into the words a matching log would contain
  ("why did checkout crash?" -> `ZeroDivisionError exception division order error`).

**Saving** (`POST /save-logs`,
[functions/save_logs_for_future_analysis/app.py](functions/save_logs_for_future_analysis/app.py)):
1. joins the log event and Claude's analysis into one text,
2. turns it into a vector of 1,024 numbers (each word hashed to one position),
3. stores the vector in an S3 Vectors index (`saved-logs` in the bucket
   `logsenseai-vectors-<account id>`), with the original text alongside.

The id is a hash of log group, time and message, so saving the same event again overwrites it.
Saving doesn't call Claude and needs no API key.

**Asking** (`POST /ask-logs`, [functions/ask_logs/app.py](functions/ask_logs/app.py)):
1. **Claude Haiku 5.5** lists the words a matching log would contain,
2. question + words become a vector the same way,
3. S3 Vectors returns the 10 closest saved events (optionally only in one log group),
4. Claude Haiku 5.5 answers using only those events and cites them as [1], [2], ...

If Claude can't be reached (for example, no API key yet), the search uses the question alone
and the matching events are still shown, with the reason.

**Using Titan instead:** once Bedrock works for the account (see Troubleshooting), set
`embeddings = "titan"` in `knowledge.tf` and run `terraform apply`. Titan matches by meaning on
its own, so step 1 of Asking is skipped. Vectors made one way can't be searched the other way:
after switching, empty the index (commands below) and save events again.

**Cost:** tiny at this size.

| | Cost |
|---|---|
| Saving one event | free (Titan: well under $0.0001) |
| Asking one question (two small Haiku calls + query) | about $0.0006 |
| Storing the vectors | a few cents per month for thousands of events |

**See what's saved, or delete it:**
```powershell
$bucket = terraform -chdir=terraform output -raw vector_bucket
# list saved events (keys and metadata)
aws s3vectors list-vectors --vector-bucket-name $bucket --index-name saved-logs --return-metadata `
  --region ap-southeast-2 --profile logSenseProject
# delete one
aws s3vectors delete-vectors --vector-bucket-name $bucket --index-name saved-logs --keys <id> `
  --region ap-southeast-2 --profile logSenseProject
```
There is no delete button in the dashboard yet.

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
| `POST /save-logs` | JSON body `{ logGroup, message, timestamp, logStream (optional), analysis (optional, the `/analyze` result) }` | `{ id, saved: true }` |
| `POST /ask-logs` | JSON body `{ question, logGroup (optional), topK (optional, default 5, max 10) }` | `{ answer, aiError, matches: [{ id, score, logGroup, timestamp, logStream, severity, errorType, message, analysis }] }` |

Examples against the local backend:
```powershell
curl.exe "http://localhost:3000/logs?log_group=/aws/lambda/logsenseai-hello&minutes=15&filter=ERROR"
curl.exe -X POST "http://localhost:3000/simulate-errors?type=validation"
curl.exe -X POST http://localhost:3000/ask-logs -H "Content-Type: application/json" `
  -d '{\"question\": \"Which errors did I save?\"}'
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
| Knowledge base: how text becomes a vector (`words` or `titan`) | `embeddings` in `terraform/knowledge.tf`; locally `$env:EMBEDDINGS` |
| Knowledge base: index name, vector size | `terraform/knowledge.tf` (`locals`, `dimension`) and `DIMENSIONS` at the top of both knowledge-base functions |
| Knowledge base: Bedrock region (Titan only) | `bedrock_region` in `terraform/knowledge.tf` (default: the app's region); locally `$env:BEDROCK_REGION` |
| Ask: model, number of saved events used, cost caps | top of `functions/ask_logs/app.py` (`MODEL`, `DEFAULT_TOP_K`, `KEYWORDS_PROMPT`, `MAX_OUTPUT_TOKENS`, `MAX_PROMPT_CHARS`) |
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
| Save to knowledge base / Ask saved logs: "VECTOR_BUCKET is not set" | Local backend: set `$env:VECTOR_BUCKET` before starting `local_api.py` (see [Run locally](#run-locally-development)) |
| Save / Ask with `embeddings = "titan"`: "The embedding model could not be used …: Operation not allowed" | AWS blocks Bedrock for the account (or that region). Check with `aws bedrock-runtime invoke-model --model-id amazon.titan-embed-text-v2:0 --body '{\"inputText\":\"hi\"}' --cli-binary-format raw-in-base64-out out.json`. If it fails in every region, ask your AWS organization admin or AWS Support to allow Bedrock, or go back to `embeddings = "words"`; if only one region, set `bedrock_region` |
| Ask saved logs finds the wrong events | With `words`, matches depend on shared words: ask with the error name or function name, or pick the log group |
| Ask saved logs: "No saved logs found yet" | Save some events first (AI popup → **Save to knowledge base**), or choose "All log groups" |
| `terraform plan`: "no such file or directory ... build/layer" | Run `.\scripts\build_layer.ps1` first |
| `terraform apply`: S3 bucket name not available | Bucket names are global; `se.tf` uses `bucket_prefix` so this shouldn't happen. If you changed it, pick a unique name |
| "running scripts is disabled" | `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once |
| More detail on a Lambda | `aws logs tail /aws/lambda/<function-name> --since 15m --region ap-southeast-2 --profile logSenseProject` |

## Remove everything from AWS

```powershell
terraform -chdir=terraform destroy
aws ssm delete-parameter --name /logsenseai/anthropic-api-key --region ap-southeast-2 --profile logSenseProject
```
This also deletes the vector bucket and every saved event. The API key parameter isn't managed by Terraform, so delete it separately. CloudWatch log
groups created by the Lambdas also stay; delete them in the CloudWatch console if you like.

## Security

- Only Cognito users you create can open the dashboard or call the API.
- Anyone who signs in can read **all** log groups in the account, so add only people you trust.
- **Analyze with AI** sends the log line, nearby log lines and nearby source code to the
  Anthropic API. E-mail addresses, IP addresses and secret-looking strings are masked first,
  but don't analyse logs that may contain other sensitive data.
- **Save to knowledge base** stores the log event and its analysis in your own AWS account
  (S3 Vectors). Saved events are **not** masked, and every signed-in user can see them
  through **Ask saved logs**. **Ask saved logs** sends your question and the matching saved
  events to the Anthropic API.
- Each Lambda has its own IAM role with only the permissions it needs.
- Never commit API keys or `.env` files; `.gitignore` already excludes `frontend/.env.local`
  and Terraform state.
