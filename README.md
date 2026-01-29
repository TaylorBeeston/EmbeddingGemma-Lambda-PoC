# EmbeddingGemma Lambda

AWS Lambda function for generating text embeddings using Google's EmbeddingGemma 300M model with queue-based async processing.

## Architecture

```
                                    Node.js Lambda (API)
                                    ┌─────────────────────┐
    Client ──POST /request──────────►  Create Job         │
            ──GET /status/:id───────►  Check Status       │
            ──GET /result/:id───────►  Get Embedding      │
            ──GET /queue────────────►  Queue Stats        │
                                    └─────────┬───────────┘
                                              │
                    ┌─────────────────────────┼─────────────────────────┐
                    │                         │                         │
                    ▼                         ▼                         ▼
            ┌───────────────┐         ┌───────────────────────────────────┐
            │   SQS Queue   │         │          DynamoDB                 │
            │ (Pending Jobs)│         │        (Jobs Table)               │
            └───────┬───────┘         └───────────────────────────────────┘
                    │                         ▲
                    │ Trigger                 │ Update Status + Store Result
                    ▼                         │
            ┌───────────────────────────────────────────┐
            │  Python Embedding Lambda (Container)       │
            │  google/embeddinggemma-300m               │
            └───────────────────────────────────────────┘
```

### Components

- **Node.js API Lambda**: Handles HTTP requests, queues jobs, returns status/results
- **Python Embedding Lambda**: Container-based Lambda with EmbeddingGemma model
- **SQS Queue**: Decouples request submission from processing
- **DynamoDB**: Stores job status and embedding results
- **Dead Letter Queue**: Captures failed jobs after 3 retries

### Specifications

- **Model**: google/embeddinggemma-300m (300M parameters, 768-dimensional embeddings)
- **Framework**: Serverless Framework with container image deployment
- **Region**: us-west-2
- **Embedding Lambda Memory**: 3008 MB
- **Embedding Lambda Timeout**: 300 seconds (5 minutes)

## Prerequisites

- Node.js 18+
- pnpm
- Docker (for building container image)
- AWS CLI configured with credentials

## Installation

```bash
# Install root dependencies
pnpm install

# Install API Lambda dependencies
cd api && pnpm install && cd ..
```

## Deployment

### 1. Configure AWS credentials

```bash
aws configure
# Enter your AWS Access Key ID, Secret Access Key, and default region (us-west-2)
```

### 2. Deploy to AWS

```bash
# Deploy the service
pnpm run deploy

# Or with a specific stage
pnpm run deploy -- --stage prod
```

This will:
- Build the Docker image with the EmbeddingGemma model
- Push the image to Amazon ECR
- Create both Lambda functions
- Set up API Gateway, SQS, and DynamoDB
- Configure all IAM permissions

### 3. Get the endpoint URL

After deployment, the API endpoint will be displayed in the output:

```
endpoints:
  POST - https://xxxxx.execute-api.us-west-2.amazonaws.com/dev/request
  GET - https://xxxxx.execute-api.us-west-2.amazonaws.com/dev/status/{jobId}
  GET - https://xxxxx.execute-api.us-west-2.amazonaws.com/dev/result/{jobId}
  GET - https://xxxxx.execute-api.us-west-2.amazonaws.com/dev/queue
  GET - https://xxxxx.execute-api.us-west-2.amazonaws.com/dev/jobs
  GET - https://xxxxx.execute-api.us-west-2.amazonaws.com/dev/health
```

## Queue-Based API Usage

### Submit embedding request

```bash
# Single text
curl -X POST https://xxxxx.execute-api.us-west-2.amazonaws.com/dev/request \
  -H 'Content-Type: application/json' \
  -d '{"text": "Hello world"}'

# Batch (up to 100 texts)
curl -X POST https://xxxxx.execute-api.us-west-2.amazonaws.com/dev/request \
  -H 'Content-Type: application/json' \
  -d '{"texts": ["Hello world", "How are you?"]}'
```

**Response:**
```json
{
  "jobId": "550e8400-e29b-41d4-a716-446655440000",
  "status": "pending",
  "createdAt": "2026-01-29T12:00:00.000Z",
  "message": "Embedding request queued for processing"
}
```

### Check job status

```bash
curl https://xxxxx.execute-api.us-west-2.amazonaws.com/dev/status/{jobId}
```

**Response:**
```json
{
  "jobId": "550e8400-e29b-41d4-a716-446655440000",
  "status": "processing",
  "createdAt": "2026-01-29T12:00:00.000Z",
  "updatedAt": "2026-01-29T12:00:05.000Z"
}
```

Status values: `pending`, `processing`, `completed`, `failed`

### Get embedding result

```bash
curl https://xxxxx.execute-api.us-west-2.amazonaws.com/dev/result/{jobId}
```

**Response (single text):**
```json
{
  "jobId": "550e8400-e29b-41d4-a716-446655440000",
  "status": "completed",
  "text": "Hello world",
  "embedding": [0.0234, -0.0156, 0.0891, ...],
  "dimension": 768,
  "model": "google/embeddinggemma-300m"
}
```

**Response (batch):**
```json
{
  "jobId": "550e8400-e29b-41d4-a716-446655440000",
  "status": "completed",
  "texts": ["Hello world", "How are you?"],
  "embeddings": [[0.0234, ...], [0.0156, ...]],
  "count": 2,
  "dimension": 768,
  "model": "google/embeddinggemma-300m"
}
```

### Get queue statistics

```bash
curl https://xxxxx.execute-api.us-west-2.amazonaws.com/dev/queue
```

**Response:**
```json
{
  "queue": {
    "messagesWaiting": 5,
    "messagesInFlight": 2
  },
  "jobs": {
    "pending": 5,
    "processing": 2,
    "completed": 100,
    "failed": 1
  }
}
```

### List jobs

```bash
# List all jobs (most recent first)
curl https://xxxxx.execute-api.us-west-2.amazonaws.com/dev/jobs

# Filter by status
curl "https://xxxxx.execute-api.us-west-2.amazonaws.com/dev/jobs?status=completed&limit=10"
```

**Response:**
```json
{
  "jobs": [
    {
      "jobId": "550e8400-e29b-41d4-a716-446655440000",
      "status": "completed",
      "createdAt": "2026-01-29T12:00:00.000Z",
      "updatedAt": "2026-01-29T12:00:10.000Z",
      "isBatch": false
    }
  ],
  "count": 1
}
```

### Health check

```bash
curl https://xxxxx.execute-api.us-west-2.amazonaws.com/dev/health
```

## Direct API (Synchronous)

The embedding Lambda also exposes direct HTTP endpoints for synchronous requests:

```bash
# Direct embedding (may timeout for complex requests)
curl -X POST https://xxxxx.execute-api.us-west-2.amazonaws.com/dev/embed \
  -H 'Content-Type: application/json' \
  -d '{"text": "Hello world"}'
```

**Note:** The queue-based API is recommended for production use to avoid timeouts.

## Project Structure

```
embedding-lambda/
├── api/
│   ├── handler.js              # Node.js API Lambda handler
│   └── package.json            # Node.js dependencies
├── src/
│   ├── handler.py              # Python embedding Lambda handler
│   ├── embedding_service.py    # EmbeddingGemma inference logic
│   └── requirements.txt        # Python dependencies
├── models/                     # Pre-downloaded model files
│   └── google/
│       └── embeddinggemma-300m/
├── Dockerfile                  # Container image definition
├── serverless.yml              # Serverless Framework config
├── package.json                # Root Node.js dependencies
├── pnpm-workspace.yaml         # pnpm workspace config
└── README.md                   # This file
```

## Performance

- **Cold Start (Embedding Lambda)**: ~5-10 seconds (model already in container)
- **Warm Invocation**: ~100-500ms
- **Memory Usage**: ~2.5-3GB during inference
- **Embedding Generation**: ~50-200ms per text

## Cost Estimates

- **Lambda (Node.js API)**: Minimal (256MB, fast execution)
- **Lambda (Embedding)**: ~$0.0000166667 per GB-second
- **API Gateway**: $3.50 per million requests
- **SQS**: $0.40 per million requests
- **DynamoDB**: On-demand pricing (~$1.25 per million writes)
- **ECR**: $0.10 per GB-month storage
- **Estimated**: ~$10-30/month for moderate usage

## Cleanup

To remove all AWS resources:

```bash
pnpm run remove
```

## Troubleshooting

### Docker build fails

Make sure Docker is running and you have sufficient disk space (model is ~1.2GB).

### Deployment fails

Check AWS credentials and permissions:
```bash
aws sts get-caller-identity
```

### Jobs stuck in pending

Check the embedding Lambda logs:
```bash
pnpm run logs
```

### Jobs failing

Check the Dead Letter Queue for failed messages. Failed jobs will have an `error` field when you fetch their status.

### Memory issues

If you see OOM errors, increase `memorySize` in `serverless.yml` for the embed function.

## License

This project uses the EmbeddingGemma model which is subject to Google's Gemma license terms.

## Resources

- [EmbeddingGemma Model Card](https://huggingface.co/google/embeddinggemma-300m)
- [Serverless Framework Docs](https://www.serverless.com/framework/docs)
- [AWS Lambda Container Images](https://docs.aws.amazon.com/lambda/latest/dg/images-create.html)
