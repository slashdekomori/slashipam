FROM python:3.14-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends arp-scan \
    && rm -rf /var/lib/apt/lists/*

COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

WORKDIR /app

COPY requirements.txt ./
RUN uv pip install --system --no-cache -r requirements.txt

COPY main.py config.toml ./

CMD ["python", "-u", "main.py", "scan"]
