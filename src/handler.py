"""
AWS Lambda handler for EmbeddingGemma embedding generation.
Supports both HTTP (API Gateway) and SQS triggers.
"""

import json
import logging
import os
import traceback
from datetime import datetime

import boto3
from embedding_service import get_embedding_service

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Initialize DynamoDB client
dynamodb = boto3.resource("dynamodb")
JOBS_TABLE = os.environ.get("JOBS_TABLE")


def get_jobs_table():
    """Get DynamoDB table resource."""
    if not JOBS_TABLE:
        raise ValueError("JOBS_TABLE environment variable not set")
    return dynamodb.Table(JOBS_TABLE)


def convert_floats_to_strings(obj):
    """Convert float values to strings for DynamoDB storage."""
    if isinstance(obj, float):
        return str(obj)
    elif isinstance(obj, list):
        return [convert_floats_to_strings(item) for item in obj]
    elif isinstance(obj, dict):
        return {k: convert_floats_to_strings(v) for k, v in obj.items()}
    return obj


def update_job_status(job_id: str, status: str, **kwargs):
    """Update job status in DynamoDB."""
    table = get_jobs_table()
    update_expr = "SET #s = :status, updatedAt = :updated"
    expr_names = {"#s": "status"}
    expr_values = {":status": status, ":updated": datetime.utcnow().isoformat() + "Z"}

    for key, value in kwargs.items():
        # Use expression attribute name for all keys to avoid reserved word issues
        expr_name = f"#{key}"
        expr_names[expr_name] = key
        # Convert floats to strings for DynamoDB
        expr_values[f":{key}"] = convert_floats_to_strings(value)
        update_expr += f", {expr_name} = :{key}"

    table.update_item(
        Key={"jobId": job_id},
        UpdateExpression=update_expr,
        ExpressionAttributeNames=expr_names,
        ExpressionAttributeValues=expr_values,
    )
    logger.info(f"Updated job {job_id} to status: {status}")


def create_response(status_code: int, body: dict) -> dict:
    """Create a standardized API Gateway response."""
    return {
        "statusCode": status_code,
        "headers": {
            "Content-Type": "application/json",
            "Access-Control-Allow-Origin": "*",
            "Access-Control-Allow-Headers": "Content-Type",
            "Access-Control-Allow-Methods": "POST, OPTIONS",
        },
        "body": json.dumps(body),
    }


def process_sqs_message(record: dict) -> None:
    """Process a single SQS message containing an embedding request."""
    body = json.loads(record["body"])
    job_id = body.get("jobId")
    text = body.get("text")
    texts = body.get("texts")

    if not job_id:
        logger.error("SQS message missing jobId")
        return

    logger.info(f"Processing job {job_id}")

    try:
        # Update status to processing
        update_job_status(job_id, "processing")

        # Get embedding service
        service = get_embedding_service()

        if texts:
            # Batch processing
            logger.info(f"Generating embeddings for {len(texts)} texts")
            embeddings = service.generate_embeddings(texts)
            update_job_status(
                job_id,
                "completed",
                embeddings=embeddings,
                dimension=service.embedding_dimension,
                model=service.model_name,
            )
        elif text:
            # Single text processing
            logger.info(f"Generating embedding for text: {text[:50]}...")
            embedding = service.generate_embedding(text)
            update_job_status(
                job_id,
                "completed",
                embedding=embedding,
                dimension=service.embedding_dimension,
                model=service.model_name,
            )
        else:
            update_job_status(job_id, "failed", error="No text or texts provided")

    except Exception as e:
        logger.error(f"Error processing job {job_id}: {e}")
        logger.error(traceback.format_exc())
        update_job_status(job_id, "failed", error=str(e))
        raise  # Re-raise to let SQS handle retry


def handle_sqs_event(event: dict, context) -> dict:
    """Handle SQS trigger event."""
    logger.info(f"Processing {len(event.get('Records', []))} SQS messages")

    for record in event.get("Records", []):
        process_sqs_message(record)

    return {
        "statusCode": 200,
        "body": json.dumps({"message": "Processed successfully"}),
    }


def handle_http_event(event: dict, context) -> dict:
    """Handle HTTP (API Gateway) event."""
    try:
        # Handle preflight OPTIONS request
        if event.get("httpMethod") == "OPTIONS":
            return create_response(200, {"message": "OK"})

        # Parse request body
        body = event.get("body", "{}")
        if isinstance(body, str):
            try:
                body = json.loads(body)
            except json.JSONDecodeError as e:
                logger.error(f"Invalid JSON in request body: {e}")
                return create_response(
                    400, {"error": "Invalid JSON in request body", "statusCode": 400}
                )

        # Get embedding service
        service = get_embedding_service()

        # Check for batch request
        if "texts" in body:
            texts = body["texts"]
            if not isinstance(texts, list):
                return create_response(
                    400, {"error": '"texts" must be an array', "statusCode": 400}
                )

            if len(texts) == 0:
                return create_response(
                    400, {"error": '"texts" array cannot be empty', "statusCode": 400}
                )

            if len(texts) > 100:
                return create_response(
                    400,
                    {
                        "error": "Maximum 100 texts allowed per request",
                        "statusCode": 400,
                    },
                )

            # Validate all texts
            for i, text in enumerate(texts):
                if not isinstance(text, str) or not text.strip():
                    return create_response(
                        400,
                        {
                            "error": f"Text at index {i} must be a non-empty string",
                            "statusCode": 400,
                        },
                    )

            # Generate embeddings
            logger.info(f"Generating embeddings for {len(texts)} texts")
            embeddings = service.generate_embeddings(texts)

            return create_response(
                200,
                {
                    "embeddings": embeddings,
                    "count": len(embeddings),
                    "dimension": service.embedding_dimension,
                    "model": service.model_name,
                },
            )

        # Single text request
        elif "text" in body:
            text = body["text"]
            if not isinstance(text, str) or not text.strip():
                return create_response(
                    400,
                    {"error": '"text" must be a non-empty string', "statusCode": 400},
                )

            # Generate embedding
            logger.info(f"Generating embedding for text: {text[:50]}...")
            embedding = service.generate_embedding(text)

            return create_response(
                200,
                {
                    "embedding": embedding,
                    "dimension": service.embedding_dimension,
                    "model": service.model_name,
                },
            )

        # Health check / ping
        elif event.get("path") == "/embed/health" or "ping" in body:
            return create_response(
                200,
                {
                    "status": "healthy",
                    "model": service.model_name,
                    "dimension": service.embedding_dimension,
                },
            )

        else:
            return create_response(
                400,
                {
                    "error": 'Request must contain "text" (string) or "texts" (array) field',
                    "statusCode": 400,
                },
            )

    except ValueError as e:
        logger.error(f"Validation error: {e}")
        return create_response(400, {"error": str(e), "statusCode": 400})
    except Exception as e:
        logger.error(f"Internal error: {e}")
        logger.error(traceback.format_exc())
        return create_response(
            500,
            {"error": "Internal server error", "message": str(e), "statusCode": 500},
        )


def handler(event, context):
    """
    Lambda handler for embedding generation.
    Supports both HTTP (API Gateway) and SQS triggers.
    """
    logger.info(f"Received event: {json.dumps(event, default=str)}")

    # Determine event type
    if "Records" in event and event["Records"]:
        first_record = event["Records"][0]
        if first_record.get("eventSource") == "aws:sqs":
            return handle_sqs_event(event, context)

    # Default to HTTP event handling
    return handle_http_event(event, context)
