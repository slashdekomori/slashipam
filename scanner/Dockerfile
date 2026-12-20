FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends arp-scan nmap && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY scanner/scanner.py .
CMD ["python", "-u", "scanner.py"]
