FROM python:3.12-slim
WORKDIR /srv
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 OPENBLAS_NUM_THREADS=1
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app app
COPY tests tests
COPY smoke.py .
COPY artifacts/metrics.json artifacts/metrics.json
CMD ["uvicorn","app.api:create","--factory","--host","0.0.0.0","--port","8050"]
