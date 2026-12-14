# LogSenseAI v2

A dashboard to browse your AWS CloudWatch logs.

```
Browser -> React dashboard -> API Gateway -> Lambda functions -> CloudWatch Logs
```

## Project layout

```
functions/                      Python Lambda functions (one folder each)
  hello/app.py                  GET /hello       say hello
  list_log_groups/app.py        GET /log-groups  list log groups
  read_application_logs/app.py  GET /logs        read one log group's logs
frontend/                       React dashboard (Vite)
scripts/local_api.py            runs the functions locally on port 3000
terraform/main.tf               all AWS resources
tests/                          Python tests (pytest)
```

## First-time setup

```powershell
py -m venv .venv
.venv\Scripts\pip install -r requirements-dev.txt
cd frontend; npm install; cd ..
aws login --profile logSenseProject
```

## Run locally

Terminal 1 - backend (http://localhost:3000):
```powershell
.venv\Scripts\python scripts\local_api.py
```

Terminal 2 - frontend (http://localhost:5173):
```powershell
cd frontend
npm run dev
```

Open http://localhost:5173. Press Ctrl+C in each terminal to stop.

## Run tests

```powershell
.venv\Scripts\python -m pytest
```

## Deploy to AWS

1. Backend (Lambdas, API) and the Amplify app:
   ```powershell
   cd terraform
   terraform init      # first time only
   terraform apply     # type yes
   cd ..
   ```

2. Frontend (build, zip, upload to Amplify). Run from the project root:
   ```powershell
   Remove-Item Env:AWS_ACCESS_KEY_ID, Env:AWS_SECRET_ACCESS_KEY -ErrorAction SilentlyContinue
   $env:AWS_PROFILE = "logSenseProject"

   cd frontend
   npm run build
   cd dist; tar -a -cf ..\dist.zip *; cd ..\..

   $appId = terraform -chdir=terraform output -raw dashboard_app_id
   $job = aws amplify create-deployment --app-id $appId --branch-name main | ConvertFrom-Json
   curl.exe -T frontend\dist.zip $job.zipUploadUrl
   aws amplify start-deployment --app-id $appId --branch-name main --job-id $job.jobId
   ```

3. Wait until this prints `"SUCCEED"`, then open the URL from
   `terraform -chdir=terraform output -raw dashboard_url`:
   ```powershell
   aws amplify get-job --app-id $appId --branch-name main --job-id $job.jobId --query job.summary.status
   ```

To delete everything from AWS: `cd terraform; terraform destroy`.

**Note:** there is no login. Anyone with the dashboard URL can read your logs.
