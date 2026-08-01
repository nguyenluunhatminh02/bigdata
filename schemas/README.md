# Data Schemas

## social_media_message.avsc

Avro schema for all social media messages flowing through the pipeline.

### Fields

| Field | Type | Description |
|-------|------|-------------|
| comment_id | string | Unique identifier |
| author | string | Comment author |
| body | string | Comment text body |
| created_utc | double | Unix timestamp |
| subreddit | string | Source subreddit/category |

### Producers emitting this schema

- simulated_producer
- reddit_producer
- hackernews_producer
- newsapi_producer
- youtube_producer
- rss_producer
- data_bot
