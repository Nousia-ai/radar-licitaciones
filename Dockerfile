FROM python:3.12-slim
WORKDIR /app
COPY pyproject.toml ./
COPY radar ./radar
RUN pip install --no-cache-dir . && useradd --system --no-create-home radar
USER radar
EXPOSE 8000
HEALTHCHECK --interval=60s --timeout=10s --start-period=20s CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/salud', timeout=8)"]
CMD ["uvicorn", "radar.api:app", "--host", "0.0.0.0", "--port", "8000"]
