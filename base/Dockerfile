FROM python:3.12-slim
WORKDIR /app
COPY base/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY base/app app
COPY base/migrations migrations
COPY webui webui
ENV IPAM_DB=/data/ipam.db WEBUI_DIR=/app/webui
VOLUME /data
EXPOSE 8080
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8080"]
