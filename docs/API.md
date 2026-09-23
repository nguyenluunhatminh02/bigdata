# API Reference

The platform exposes three API surfaces:

1. **Dashboard REST API** -- HTTP endpoints on port 8008 for querying sentiment data
2. **Dashboard WebSocket API** -- Real-time push on port 8008
3. **NLP FastAPI Service** -- REST endpoints on port 8000 for text preprocessing and sentiment analysis

---

## Dashboard REST API

Base URL: `http://localhost:8008`

### Authentication

The dashboard API has no built-in authentication. In production, deploy behind a reverse proxy (nginx, Traefik) for access control.

---

### GET /api/stats

Returns aggregated sentiment statistics for a time range.

**Query Parameters**

| Parameter | Type | Default | Description |
|---|---|---|---|
| `range` | string | `1m` | Time window. One of: `1m`, `5m`, `15m`, `1h`, `24h`, `all` |
| `q` | string | (none) | Keyword filter (searches body text) |

**Example Request**

```
GET /api/stats?range=1h
GET /api/stats?range=24h&q=AI
```

**Example Response** (200 OK)

```json
{
  "data": {
    "total": 15234,
    "positive": 8234,
    "negative": 2134,
    "neutral": 4866,
    "avg_score": 0.1254,
    "subreddits": {
      "technology": 4523,
      "science": 2104,
      "programming": 1892,
      "simulated_twitter": 6715
    },
    "timestamp": "2026-07-24T12:00:00+00:00"
  }
}
```

**Field Descriptions**

| Field | Type | Description |
|---|---|---|
| `total` | integer | Total documents matching the query |
| `positive` | integer | Count of POSITIVE-labeled documents |
| `negative` | integer | Count of NEGATIVE-labeled documents |
| `neutral` | integer | Count of NEUTRAL-labeled documents |
| `avg_score` | float | Average VADER compound score (-1.0 to 1.0) |
| `subreddits` | object | Per-source/Subreddit document counts |
| `timestamp` | string (ISO 8601) | When the query was executed |

---

### GET /api/comments

Returns individual comments with sentiment scores.

**Query Parameters**

| Parameter | Type | Default | Description |
|---|---|---|---|
| `limit` | integer | `10` | Maximum number of comments to return |
| `sentiment` | string | `all` | Filter by label: `all`, `POSITIVE`, `NEGATIVE`, `NEUTRAL` |
| `q` | string | (none) | Keyword search in body text |

**Example Request**

```
GET /api/comments?limit=5&sentiment=NEGATIVE
GET /api/comments?limit=10&q=climate
```

**Example Response** (200 OK)

```json
{
  "data": [
    {
      "author": "user123",
      "body": "This product is absolutely terrible, worst purchase ever!",
      "sentiment_label": "NEGATIVE",
      "sentiment_score": -0.8423,
      "timestamp": "2026-07-24T11:59:30+00:00",
      "subreddit": "technology"
    },
    {
      "author": "cool_dev42",
      "body": "Great update, loving the new features!",
      "sentiment_label": "POSITIVE",
      "sentiment_score": 0.7431,
      "timestamp": "2026-07-24T11:59:28+00:00",
      "subreddit": "programming"
    }
  ]
}
```

---

### GET /api/search

Full-text search with combined stats and comment results.

**Query Parameters**

| Parameter | Type | Default | Description |
|---|---|---|---|
| `q` | string | **(required)** | Keyword to search for in comment body |
| `range` | string | `all` | Time window filter |

**Example Request**

```
GET /api/search?q=bitcoin&range=24h
```

**Example Response** (200 OK)

```json
{
  "stats": {
    "total": 432,
    "positive": 187,
    "negative": 145,
    "neutral": 100,
    "avg_score": 0.0342,
    "subreddits": {
      "CryptoCurrency": 198,
      "Bitcoin": 152,
      "simulated_twitter": 82
    },
    "timestamp": "2026-07-24T12:00:00+00:00"
  },
  "comments": [
    {
      "author": "hodler99",
      "body": "Bitcoin to the moon!",
      "sentiment_label": "POSITIVE",
      "sentiment_score": 0.6249,
      "timestamp": "2026-07-24T11:45:00+00:00",
      "subreddit": "CryptoCurrency"
    }
  ]
}
```

**Error Response** (400 Bad Request)

```json
{
  "error": "missing q param"
}
```

---

### GET /api/scores

Returns sentiment score distribution across buckets.

**Query Parameters**

| Parameter | Type | Default | Description |
|---|---|---|---|
| `range` | string | `1h` | Time window filter |
| `q` | string | (none) | Keyword filter |

**Example Request**

```
GET /api/scores?range=24h
```

**Example Response** (200 OK)

```json
{
  "data": [
    {"key": "very_neg", "count": 234},
    {"key": "neg", "count": 891},
    {"key": "slightly_neg", "count": 1456},
    {"key": "neutral", "count": 3456},
    {"key": "slightly_pos", "count": 2890},
    {"key": "pos", "count": 4123},
    {"key": "very_pos", "count": 1234}
  ]
}
```

**Score Bucket Ranges**

| Key | Score Range |
|---|---|
| `very_neg` | -1.0 to -0.6 |
| `neg` | -0.6 to -0.2 |
| `slightly_neg` | -0.2 to -0.05 |
| `neutral` | -0.05 to 0.05 |
| `slightly_pos` | 0.05 to 0.2 |
| `pos` | 0.2 to 0.6 |
| `very_pos` | 0.6 to 1.0 |

---

### GET /api/trend

Returns time-series sentiment data for sparkline charts.

**Query Parameters**

| Parameter | Type | Default | Description |
|---|---|---|---|
| `range` | string | `1h` | Time window filter |

**Example Request**

```
GET /api/trend?range=1h
```

**Example Response** (200 OK)

```json
{
  "data": [
    {
      "timestamp": "2026-07-24T11:30:00+00:00",
      "avg_score": 0.1245,
      "positive": 145,
      "negative": 23,
      "neutral": 67
    },
    {
      "timestamp": "2026-07-24T11:30:30+00:00",
      "avg_score": 0.0987,
      "positive": 132,
      "negative": 34,
      "neutral": 71
    }
  ]
}
```

---

### GET /api/health

Elasticsearch health check.

**Example Request**

```
GET /api/health
```

**Example Response** (200 OK)

```json
{
  "status": "ok",
  "cluster_name": "docker-cluster",
  "version": "8.12.0"
}
```

**Error Response** (200 with error status)

```json
{
  "status": "error",
  "message": "Connection refused"
}
```

---

## WebSocket API

Endpoint: `ws://localhost:8008`

### Connection

Connect via standard WebSocket:

```javascript
const ws = new WebSocket('ws://localhost:8008');

ws.onmessage = (event) => {
  const data = JSON.parse(event.data);
  console.log('Stats:', data.stats);
  console.log('Comments:', data.comments);
  console.log('Anomaly:', data.anomaly);
};
```

### Server Push Messages

The server pushes a JSON message every ~2 seconds to all connected clients:

```json
{
  "stats": {
    "total": 15234,
    "positive": 8234,
    "negative": 2134,
    "neutral": 4866,
    "avg_score": 0.1254,
    "subreddits": {
      "technology": 4523,
      "programming": 1892
    },
    "timestamp": "2026-07-24T12:00:00+00:00"
  },
  "comments": [
    {
      "author": "user123",
      "body": "Sample comment text...",
      "sentiment_label": "POSITIVE",
      "sentiment_score": 0.65,
      "timestamp": "2026-07-24T11:59:30+00:00",
      "subreddit": "technology"
    }
  ],
  "anomaly": null
}
```

### Anomaly Alert Message

When a sentiment anomaly is detected (z-score > 2.5), the `anomaly` field is populated:

```json
{
  "stats": {},
  "comments": [],
  "anomaly": {
    "type": "negative_spike",
    "zscore": 3.42,
    "neg_ratio": 0.45,
    "message": "Negative spike!",
    "timestamp": "2026-07-24T12:00:00+00:00"
  }
}
```

Possible anomaly types: `negative_spike`, `positive_surge`.

### Crawl Commands (Client to Server)

The WebSocket accepts crawl commands from the dashboard crawl bar (no chat layer):

**Send**:
```json
{
  "type": "crawl",
  "command": "crawl AI 3 bài"
}
```

**Receive** (synchronous result / async ack):
```json
{
  "type": "crawl_response",
  "text": "⏳ Đang crawl **AI** (3 bài)... Tôi sẽ báo khi xong!"
}
```

Background keyword crawls also push a `crawl_update` frame to all connected
clients when they finish.

Supported commands:
- `crawl <keyword> <N> bài` → Google News search + scrape + Kafka
- `scrape <url>` → single-URL scrape + Kafka (SSRF-guarded by `CRAWL_ALLOWED_HOSTS`)
- `crawl status` → current crawl tasks
- `crawl stop <task_id>` → cancel a running crawl
- `crawl RSS <source>` → trigger RSS ingest for a source

Rate limiting: per-connection budget (3 commands / 10s → 429 text reply) and a
global 1-concurrent-keyword-crawl cap (60s refill).

---

## NLP FastAPI Service

Base URL: `http://localhost:8000`

Interactive docs at `http://localhost:8000/docs` (Swagger UI).

---

### POST /predict

Analyze sentiment of a single text.

**Request Body** (`application/json`)

```json
{
  "comment_id": "test_001",
  "author": "test_user",
  "subreddit": "technology",
  "body": "I love this new feature, it's amazing! 😊",
  "created_utc": 1700000000.0
}
```

**Response** (200 OK)

```json
{
  "comment_id": "test_001",
  "author": "test_user",
  "subreddit": "technology",
  "body": "I love this new feature, it's amazing! 😊",
  "cleaned_body": "i love this new feature it amazing happy",
  "filtered_words": ["love", "new", "feature", "amazing", "happy"],
  "word_cloud_text": "[love, new, feature, amazing, happy]",
  "sentiment_score": 0.8245,
  "sentiment_label": "POSITIVE"
}
```

**Field Descriptions**

| Field | Type | Description |
|---|---|---|
| `body` | string | Original input text |
| `cleaned_body` | string | Text after emoji normalization, URL/mention removal, and lowercasing |
| `filtered_words` | array[string] | Tokens after stopword removal and length filtering |
| `word_cloud_text` | string | Formatted token list (first 15 tokens) |
| `sentiment_score` | float | VADER compound score (-1.0 to 1.0) |
| `sentiment_label` | string | `POSITIVE`, `NEGATIVE`, or `NEUTRAL` |

---

### POST /batch_predict

Analyze sentiment of multiple texts in one request.

**Request Body** (`application/json`)

```json
[
  {
    "body": "This is fantastic!",
    "author": "user1",
    "subreddit": "general"
  },
  {
    "body": "I hate this bug, it crashes constantly",
    "author": "user2",
    "subreddit": "general"
  }
]
```

**Response** (200 OK)

```json
[
  {
    "comment_id": "unknown",
    "author": "user1",
    "subreddit": "general",
    "body": "This is fantastic!",
    "cleaned_body": "this is fantastic",
    "filtered_words": ["fantastic"],
    "word_cloud_text": "[fantastic]",
    "sentiment_score": 0.6249,
    "sentiment_label": "POSITIVE"
  },
  {
    "comment_id": "unknown",
    "author": "user2",
    "subreddit": "general",
    "body": "I hate this bug, it crashes constantly",
    "cleaned_body": "i hate this bug it crashes constantly",
    "filtered_words": ["hate", "bug", "crashes", "constantly"],
    "word_cloud_text": "[hate, bug, crashes, constantly]",
    "sentiment_score": -0.7717,
    "sentiment_label": "NEGATIVE"
  }
]
```

---

### GET /health

NLP service health check.

**Example Request**

```
GET http://localhost:8000/health
```

**Example Response** (200 OK)

```json
{
  "status": "healthy",
  "service": "NLP Sentiment Analysis API",
  "version": "1.0.0",
  "engine": "VADER + Custom Preprocessor"
}
```

---

## Error Handling

All API endpoints return standard HTTP status codes:

| Code | Meaning |
|---|---|
| 200 | Success |
| 400 | Bad request (missing required parameters) |
| 404 | Resource not found |
| 500 | Internal server error |

Error responses follow this format:

```json
{
  "detail": "Error description here"
}
```

---

## Rate Limiting

The APIs do not have built-in rate limiting. Consider adding a reverse proxy (nginx, Traefik) with rate limiting for production deployments.

---

## Related Documentation

- [Architecture Overview](ARCHITECTURE.md)
- [Quickstart Guide](../QUICKSTART.md)
- [Deployment Guide](DEPLOYMENT.md)
