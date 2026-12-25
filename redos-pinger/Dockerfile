FROM python:3.12-slim-bookworm

ENV PYTHONUNBUFFERED=1

RUN apt-get update \
    && apt-get install -y --no-install-recommends iputils-ping \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY redos-pinger/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY redos-pinger/pinger.py .

CMD ["python", "pinger.py"]
