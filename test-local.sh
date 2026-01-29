#!/bin/bash

# Local testing script for the embedding lambda

echo "Building Docker image..."
docker build -t embedding-lambda .

echo ""
echo "Starting container..."
docker run -d -p 9000:8080 --name embedding-lambda-test embedding-lambda

echo ""
echo "Waiting for container to start..."
sleep 5

echo ""
echo "Testing health endpoint..."
curl -X POST http://localhost:9000/2015-03-31/functions/function/invocations \
  -H 'Content-Type: application/json' \
  -d '{
    "body": "{}",
    "httpMethod": "GET",
    "path": "/health"
  }' | python3 -m json.tool

echo ""
echo "Testing embed endpoint with single text..."
curl -X POST http://localhost:9000/2015-03-31/functions/function/invocations \
  -H 'Content-Type: application/json' \
  -d '{
    "body": "{\"text\": \"Hello world, this is a test\"}",
    "httpMethod": "POST",
    "path": "/embed"
  }' | python3 -m json.tool

echo ""
echo "Testing embed endpoint with batch..."
curl -X POST http://localhost:9000/2015-03-31/functions/function/invocations \
  -H 'Content-Type: application/json' \
  -d '{
    "body": "{\"texts\": [\"First text\", \"Second text\", \"Third text\"]}",
    "httpMethod": "POST",
    "path": "/embed"
  }' | python3 -m json.tool

echo ""
echo "Cleaning up..."
docker stop embedding-lambda-test
docker rm embedding-lambda-test

echo ""
echo "Done!"