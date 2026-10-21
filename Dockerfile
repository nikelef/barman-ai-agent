FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 BARMAN_HOST=0.0.0.0 PORT=8787 BARMAN_DATA_DIR=/app/data
WORKDIR /app
COPY pyproject.toml requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY barman ./barman
RUN useradd --uid 10001 --create-home barman && mkdir -p /app/data && chown -R barman:barman /app
USER barman
VOLUME ["/app/data"]
EXPOSE 8787
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8787/health/ready',timeout=4)"
CMD ["python", "-m", "barman"]

