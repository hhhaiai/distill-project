FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app
COPY requirements.txt ./
RUN python -m pip install --no-cache-dir -r requirements.txt
COPY . .

EXPOSE 8787
CMD ["python", "scripts/web.py", "--host", "0.0.0.0", "--port", "8787", "--output-base", "/data/output"]
