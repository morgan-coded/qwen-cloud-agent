FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

WORKDIR /app

COPY requirements.txt ./
RUN python -m pip install --no-cache-dir -r requirements.txt

COPY memagent ./memagent
COPY tests ./tests
COPY README.md MEMORY_DESIGN.md ARCHITECTURE.md PROOF_ALIBABA_CLOUD.md LICENSE .env.example .gitignore ./

CMD ["python", "-m", "memagent.eval", "--mock", "--report", "json"]
