import { DynamoDBClient } from "@aws-sdk/client-dynamodb";
import {
  DynamoDBDocumentClient,
  PutCommand,
  GetCommand,
  QueryCommand,
  ScanCommand,
} from "@aws-sdk/lib-dynamodb";
import { SQSClient, SendMessageCommand, GetQueueAttributesCommand } from "@aws-sdk/client-sqs";
import { randomUUID } from "node:crypto";

// Initialize clients
const dynamoClient = new DynamoDBClient({});
const docClient = DynamoDBDocumentClient.from(dynamoClient);
const sqsClient = new SQSClient({});

// Environment variables
const JOBS_TABLE = process.env.JOBS_TABLE;
const QUEUE_URL = process.env.QUEUE_URL;

// Helper to convert string arrays back to numbers (embeddings stored as strings in DynamoDB)
const parseEmbedding = (embedding) => {
  if (!embedding) return embedding;
  if (Array.isArray(embedding)) {
    return embedding.map(v => typeof v === "string" ? Number.parseFloat(v) : v);
  }
  return embedding;
};

const parseEmbeddings = (embeddings) => {
  if (!embeddings) return embeddings;
  if (Array.isArray(embeddings)) {
    return embeddings.map(parseEmbedding);
  }
  return embeddings;
};

// Helper to create HTTP response
const response = (statusCode, body) => ({
  statusCode,
  headers: {
    "Content-Type": "application/json",
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Allow-Headers": "Content-Type",
    "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
  },
  body: JSON.stringify(body),
});

// POST /request - Submit a new embedding request
async function submitRequest(event) {
  try {
    const body = JSON.parse(event.body || "{}");
    
    // Validate input
    const text = body.text;
    const texts = body.texts;
    
    if (!text && !texts) {
      return response(400, { error: 'Request must contain "text" or "texts" field' });
    }
    
    if (text && texts) {
      return response(400, { error: 'Request must contain either "text" or "texts", not both' });
    }
    
    if (text && (typeof text !== "string" || !text.trim())) {
      return response(400, { error: '"text" must be a non-empty string' });
    }
    
    if (texts) {
      if (!Array.isArray(texts) || texts.length === 0) {
        return response(400, { error: '"texts" must be a non-empty array' });
      }
      if (texts.length > 100) {
        return response(400, { error: "Maximum 100 texts allowed per request" });
      }
      for (let i = 0; i < texts.length; i++) {
        if (typeof texts[i] !== "string" || !texts[i].trim()) {
          return response(400, { error: `Text at index ${i} must be a non-empty string` });
        }
      }
    }
    
    const jobId = randomUUID();
    const now = new Date().toISOString();
    const isBatch = !!texts;
    
    // Create job record in DynamoDB
    const jobItem = {
      jobId,
      status: "pending",
      createdAt: now,
      updatedAt: now,
      isBatch,
      ...(text ? { text } : { texts }),
    };
    
    await docClient.send(new PutCommand({
      TableName: JOBS_TABLE,
      Item: jobItem,
    }));
    
    // Send message to SQS
    await sqsClient.send(new SendMessageCommand({
      QueueUrl: QUEUE_URL,
      MessageBody: JSON.stringify({
        jobId,
        ...(text ? { text } : { texts }),
      }),
    }));
    
    return response(202, {
      jobId,
      status: "pending",
      createdAt: now,
      message: "Embedding request queued for processing",
    });
  } catch (err) {
    console.error("Error submitting request:", err);
    return response(500, { error: "Failed to submit request", message: err.message });
  }
}

// GET /status/{jobId} - Get job status
async function getStatus(jobId) {
  try {
    const result = await docClient.send(new GetCommand({
      TableName: JOBS_TABLE,
      Key: { jobId },
      ProjectionExpression: "jobId, #s, createdAt, updatedAt, #e, isBatch",
      ExpressionAttributeNames: {
        "#s": "status",
        "#e": "error",
      },
    }));
    
    if (!result.Item) {
      return response(404, { error: "Job not found" });
    }
    
    return response(200, result.Item);
  } catch (err) {
    console.error("Error getting status:", err);
    return response(500, { error: "Failed to get job status", message: err.message });
  }
}

// GET /result/{jobId} - Get completed embedding result
async function getResult(jobId) {
  try {
    const result = await docClient.send(new GetCommand({
      TableName: JOBS_TABLE,
      Key: { jobId },
    }));
    
    if (!result.Item) {
      return response(404, { error: "Job not found" });
    }
    
    const job = result.Item;
    
    if (job.status === "pending" || job.status === "processing") {
      return response(202, {
        jobId,
        status: job.status,
        message: "Embedding is still being processed",
      });
    }
    
    if (job.status === "failed") {
      return response(200, {
        jobId,
        status: "failed",
        error: job.error,
      });
    }
    
    // Return the full result for completed jobs
    const responseBody = {
      jobId,
      status: job.status,
      createdAt: job.createdAt,
      updatedAt: job.updatedAt,
      model: job.model,
      dimension: job.dimension,
    };
    
    if (job.isBatch) {
      responseBody.texts = job.texts;
      responseBody.embeddings = parseEmbeddings(job.embeddings);
      responseBody.count = job.embeddings?.length;
    } else {
      responseBody.text = job.text;
      responseBody.embedding = parseEmbedding(job.embedding);
    }
    
    return response(200, responseBody);
  } catch (err) {
    console.error("Error getting result:", err);
    return response(500, { error: "Failed to get result", message: err.message });
  }
}

// GET /queue - Get queue statistics
async function getQueueStats() {
  try {
    // Get SQS queue attributes
    const queueAttrs = await sqsClient.send(new GetQueueAttributesCommand({
      QueueUrl: QUEUE_URL,
      AttributeNames: [
        "ApproximateNumberOfMessages",
        "ApproximateNumberOfMessagesNotVisible",
      ],
    }));
    
    // Count jobs by status in DynamoDB
    const statusCounts = { pending: 0, processing: 0, completed: 0, failed: 0 };
    
    for (const status of ["pending", "processing", "completed", "failed"]) {
      const result = await docClient.send(new QueryCommand({
        TableName: JOBS_TABLE,
        IndexName: "status-createdAt-index",
        KeyConditionExpression: "#s = :status",
        ExpressionAttributeNames: { "#s": "status" },
        ExpressionAttributeValues: { ":status": status },
        Select: "COUNT",
      }));
      statusCounts[status] = result.Count || 0;
    }
    
    return response(200, {
      queue: {
        messagesWaiting: Number.parseInt(queueAttrs.Attributes?.ApproximateNumberOfMessages || "0", 10),
        messagesInFlight: Number.parseInt(queueAttrs.Attributes?.ApproximateNumberOfMessagesNotVisible || "0", 10),
      },
      jobs: statusCounts,
    });
  } catch (err) {
    console.error("Error getting queue stats:", err);
    return response(500, { error: "Failed to get queue stats", message: err.message });
  }
}

// GET /jobs - List jobs with optional status filter
async function listJobs(event) {
  try {
    const queryParams = event.queryStringParameters || {};
    const status = queryParams.status;
    const limit = Math.min(Number.parseInt(queryParams.limit, 10) || 50, 100);
    
    let result;
    
    if (status) {
      // Query by status using GSI
      result = await docClient.send(new QueryCommand({
        TableName: JOBS_TABLE,
        IndexName: "status-createdAt-index",
        KeyConditionExpression: "#s = :status",
        ExpressionAttributeNames: { "#s": "status" },
        ExpressionAttributeValues: { ":status": status },
        Limit: limit,
        ScanIndexForward: false, // Most recent first
        ProjectionExpression: "jobId, #s, createdAt, updatedAt, isBatch",
      }));
    } else {
      // Scan all jobs (less efficient but necessary without status filter)
      result = await docClient.send(new ScanCommand({
        TableName: JOBS_TABLE,
        Limit: limit,
        ProjectionExpression: "jobId, #s, createdAt, updatedAt, isBatch",
        ExpressionAttributeNames: { "#s": "status" },
      }));
    }
    
    return response(200, {
      jobs: result.Items || [],
      count: result.Items?.length || 0,
    });
  } catch (err) {
    console.error("Error listing jobs:", err);
    return response(500, { error: "Failed to list jobs", message: err.message });
  }
}

// Main handler - route requests
export async function handler(event, context) {
  console.log("Received event:", JSON.stringify(event, null, 2));
  
  const method = event.httpMethod || event.requestContext?.http?.method;
  const path = event.path || event.rawPath;
  
  // Handle CORS preflight
  if (method === "OPTIONS") {
    return response(200, { message: "OK" });
  }
  
  // Route requests
  if (method === "POST" && path === "/request") {
    return submitRequest(event);
  }
  
  if (method === "GET" && path.startsWith("/status/")) {
    const jobId = path.split("/status/")[1];
    return getStatus(jobId);
  }
  
  if (method === "GET" && path.startsWith("/result/")) {
    const jobId = path.split("/result/")[1];
    return getResult(jobId);
  }
  
  if (method === "GET" && path === "/queue") {
    return getQueueStats();
  }
  
  if (method === "GET" && path === "/jobs") {
    return listJobs(event);
  }
  
  if (method === "GET" && path === "/health") {
    return response(200, { 
      status: "healthy", 
      service: "embedding-api",
      timestamp: new Date().toISOString(),
    });
  }
  
  return response(404, { error: "Not found", path });
}
