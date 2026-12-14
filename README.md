# LogSenseAI v2

AI-powered log analysis, built from scratch on AWS Lambda with automated CI/CD.

## Roadmap

- [x] 1. Git repository set up
- [x] 2. Lambda hello-world handler + unit test
- [ ] 3. Terraform infrastructure + first deploy
- [ ] 4. GitHub Actions CI/CD (OIDC auth, test on PR, deploy on merge)

## Project layout

```
src/hello/app.py         Lambda handler (lambda_handler)
src/hello/requirements.txt  runtime deps for this function
tests/                   unit tests (pytest)
```

## Deploy with Terraform

All infrastructure is in one file: [terraform/main.tf](terraform/main.tf) (region `ap-south-1`).

```bash
aws login              # refresh AWS credentials
cd terraform
terraform init         # download the AWS plugin (first time only)
terraform plan         # preview what will be created
terraform apply        # create it; prints the url
curl "$(terraform output -raw url)?name=Sam"
terraform destroy      # delete everything
```

## Run tests locally

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/pytest
```
