FROM golang:1.22-bookworm AS agent-builder
WORKDIR /src/redos-agent
COPY redos-agent/ ./
RUN VERSION="$(tr -d '[:space:]' < VERSION)" \
    && CGO_ENABLED=0 GOOS=linux GOARCH=amd64 \
       go build -trimpath -ldflags "-s -w -X main.version=${VERSION}" \
       -o /out/redos-agent .

FROM python:3.12-slim-bookworm
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
       sshpass openssh-client iputils-ping ca-certificates \
    && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir "ansible-core" "psycopg[binary]>=3.2"

WORKDIR /app
COPY redos-agent/VERSION /app/redos-agent/VERSION
COPY redos-agent/redos-agent.service /app/redos-agent/redos-agent.service
COPY --from=agent-builder /out/redos-agent /app/redos-agent/dist/redos-agent
COPY ansible/deploy-agent.yml /app/ansible/deploy-agent.yml
COPY ansible/inventory.py /app/ansible/inventory.py
COPY ansible/roles/ /app/ansible/roles/
COPY redos-controller/controller.py /app/redos-controller/controller.py

ENV PYTHONUNBUFFERED=1
CMD ["python", "redos-controller/controller.py"]
