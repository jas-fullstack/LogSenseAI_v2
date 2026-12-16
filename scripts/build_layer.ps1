# Download the anthropic package for Lambda (Linux, Python 3.13) into terraform/build/layer/python.
# Run before terraform plan/apply, and again to update the package:  .\scripts\build_layer.ps1
$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot -Parent
$target = Join-Path $root "terraform\build\layer\python"   # Lambda looks for layer packages in python/

if (Test-Path $target) { Remove-Item -Recurse -Force $target }

# --platform/--python-version: download Linux packages (Lambda runs Linux), not Windows ones.
# --no-compile: skip .pyc files for your PC's Python, which Lambda can't use (halves the size).
# Same version as requirements-dev.txt, so tests and Lambda use the same SDK.
& "$root\.venv\Scripts\python.exe" -m pip install "anthropic==2.22.0" --target $target `
    --platform manylinux2014_x86_64 --implementation cp --python-version 3.13 `
    --only-binary=:all: --no-compile --upgrade --quiet
if ($LASTEXITCODE -ne 0) { throw "pip install failed" }

Write-Host "Layer ready: $target"
