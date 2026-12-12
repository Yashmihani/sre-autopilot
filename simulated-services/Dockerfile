FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app

COPY simulated-services/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

# Single source of truth for simulation behaviour (shared with CloudSimAdapter)
COPY backend/app/simulation/model.py ./model.py
COPY simulated-services/service.py ./service.py

RUN useradd --create-home --uid 10001 appuser
USER appuser

EXPOSE 8080
HEALTHCHECK --interval=10s --timeout=3s --start-period=5s --retries=2 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/health', timeout=2)"

CMD ["uvicorn", "service:app", "--host", "0.0.0.0", "--port", "8080", "--no-access-log"]