# Alibaba Cloud deployment proof template

This file is intentionally a template. Real deployment, live Qwen/DashScope
smoke tests, screen recording, and cloud account actions are human/out-of-scope
for the offline build.

## Deployment Summary

- Date/time:
- Deployer:
- Alibaba Cloud region:
- ECS instance id:
- Container image digest:
- Runtime command:
- Public or private endpoint:
- `QWEN_MOCK=0` confirmed:
- `QWEN_MODEL` confirmed from launch-day rules:

## DashScope / Qwen Evidence

- Base URL used:
- Model id used:
- Request id or trace id:
- Redacted response excerpt:
- Confirmation that no non-Qwen judged model was used:

## ECS Evidence

- ECS console screenshot or CLI output path:
- Container health check output:
- `/health` response:
- Authorized `/chat` response with bearer token:

## OSS Evidence

- Bucket:
- Object key for verification packet:
- Object key for checkpoint packet:
- Redacted CLI or console evidence:

## RDS or Tablestore Evidence

- Backend selected:
- Instance/table id:
- Migration or connection evidence:
- Confirmation that local SQLite remains the offline fallback:

## Human Checkpoint Evidence

- Critical action demonstrated:
- Checkpoint status before human approval:
- Human approval or rejection record:
- Memory outcome log id:

## Secrets Hygiene

- API keys stored only as runtime secrets or environment variables:
- No API key or real token committed:
- Secret scan command and result:
