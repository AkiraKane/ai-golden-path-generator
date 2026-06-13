FROM python:3.12-slim

WORKDIR /app

COPY src/ ./src/

RUN useradd --create-home appuser
USER appuser

ENTRYPOINT ["python", "-m", "src.main"]
