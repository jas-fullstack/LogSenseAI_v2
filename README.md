# LogSenseAI v2

AI-powered log analysis, built from scratch on AWS Lambda with automated CI/CD.

## Roadmap

- [x] 1. Git repository set up
- [x] 2. Lambda hello-world handler + unit test
- [ ] 3. AWS SAM template + first deploy
- [ ] 4. GitHub Actions CI/CD (OIDC auth, test on PR, deploy on merge)

## Project layout

```
src/hello/app.py         Lambda handler (lambda_handler)
src/hello/requirements.txt  runtime deps for this function
tests/                   unit tests (pytest)
```

## Run tests locally

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/pytest
```
