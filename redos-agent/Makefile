VERSION_FILE := $(dir $(lastword $(MAKEFILE_LIST)))VERSION
VERSION ?= $(strip $(shell cat $(VERSION_FILE) 2>/dev/null || echo dev))

.PHONY: build test
build:
	mkdir -p dist
	CGO_ENABLED=0 GOOS=linux GOARCH=amd64 go build -trimpath -ldflags "-s -w -X main.version=$(VERSION)" -o dist/redos-agent .

test:
	go test ./...
