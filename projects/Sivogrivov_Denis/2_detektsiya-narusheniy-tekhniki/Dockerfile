FROM python:3.11-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
RUN apt-get update && apt-get install -y --no-install-recommends libglib2.0-0 libgl1 && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
RUN pip install --no-cache-dir torch==2.6.0 torchvision==0.21.0 --index-url https://download.pytorch.org/whl/cpu && pip install --no-cache-dir -r requirements.txt
ARG INSTALL_ULTRALYTICS=0
RUN if [ "$INSTALL_ULTRALYTICS" = "1" ]; then pip install --no-cache-dir ultralytics==8.3.150; fi
COPY app app
COPY artifacts artifacts
COPY tests tests
CMD ["uvicorn","app.api:app","--host","0.0.0.0","--port","8000"]
