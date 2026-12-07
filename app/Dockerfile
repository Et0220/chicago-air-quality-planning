FROM python:3.15-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 AIR_QUALITY_APP_AUTH=gcp
WORKDIR /opt/chicago
COPY app/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && useradd -m -u 10005 appuser
COPY app/ /opt/chicago/app/
COPY mcp/server.py /opt/chicago/mcp/server.py
COPY warehouse/ /opt/chicago/warehouse/
COPY .streamlit/config.toml /opt/chicago/.streamlit/config.toml
USER appuser
EXPOSE 8080
CMD ["python", "-m", "streamlit", "run", "app/dashboard.py", "--server.address=0.0.0.0", "--server.port=8080"]
