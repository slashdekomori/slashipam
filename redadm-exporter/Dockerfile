FROM python:3.12-slim

WORKDIR /app

COPY redadm-exporter/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY redadm-exporter/redadm_computers.py redadm-exporter/get_token.py redadm-exporter/sync.py ./

ENV PYTHONUNBUFFERED=1
CMD ["python", "-u", "sync.py"]