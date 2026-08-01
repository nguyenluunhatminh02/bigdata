"""
NLP Sentiment Analysis & Advanced Preprocessing Microservice
Provides REST API endpoints for sentiment classification, emoji handling,
stopword removal, and word tokenization.

Exposes Prometheus metrics at /metrics for pipeline observability.
"""

import re
import os
import time
import uvicorn
from typing import List, Dict, Any, Optional
from fastapi import FastAPI, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel
from prometheus_client import Counter, Histogram, Gauge, generate_latest, REGISTRY
import nltk
from nltk.sentiment.vader import SentimentIntensityAnalyzer

# Ensure NLTK VADER lexicon is downloaded
try:
    nltk.data.find('sentiment/vader_lexicon.zip')
except LookupError:
    nltk.download('vader_lexicon', quiet=True)

app = FastAPI(
    title="Reddit Sentiment Analysis API",
    description="Microservice for advanced NLP text preprocessing and sentiment classification",
    version="1.0.0"
)

# Initialize VADER Analyzer
vader = SentimentIntensityAnalyzer()

# =========================================================================
# Prometheus Metrics
# =========================================================================
SENTIMENT_REQUESTS = Counter(
    "sentiment_requests_total",
    "Total number of sentiment analysis requests",
    ["endpoint", "status"],
)

SENTIMENT_DURATION = Histogram(
    "sentiment_request_duration_seconds",
    "Request duration in seconds for sentiment endpoints",
    ["endpoint"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0),
)

SENTIMENT_SCORE = Gauge(
    "sentiment_score",
    "Most recently computed compound sentiment score, labeled by subreddit",
    ["subreddit"],
)

SENTIMENT_LABEL_COUNT = Counter(
    "sentiment_label_total",
    "Count of sentiment predictions by label",
    ["label"],
)

# Common English Stopwords
STOPWORDS = set([
    'a', 'about', 'above', 'after', 'again', 'against', 'all', 'am', 'an', 'and', 'any', 'are', "aren't",
    'as', 'at', 'be', 'because', 'been', 'before', 'being', 'below', 'between', 'both', 'but', 'by', "can't",
    'cannot', 'could', "couldn't", 'did', "didn't", 'do', 'does', "doesn't", 'doing', "don't", 'down', 'during',
    'each', 'few', 'for', 'from', 'further', 'had', "hadn't", 'has', "hasn't", 'have', "haven't", 'having',
    'he', "he'd", "he'll", "he's", 'her', 'here', "here's", 'hers', 'herself', 'him', 'himself', 'his', 'how',
    "how's", 'i', "i'd", "i'll", "i'm", "i've", 'if', 'in', 'into', 'is', "isn't", 'it', "it's", 'its', 'itself',
    "let's", 'me', 'more', 'most', "mustn't", 'my', 'myself', 'no', 'nor', 'not', 'of', 'off', 'on', 'once',
    'only', 'or', 'other', 'ought', 'our', 'ours', 'ourselves', 'out', 'over', 'own', 'same', "shan't", 'she',
    "she'd", "she'll", "she's", 'should', "shouldn't", 'so', 'some', 'such', 'than', 'that', "that's", 'the',
    'their', 'theirs', 'them', 'themselves', 'then', 'there', "there's", 'these', 'they', "they'd", "they'll",
    "they're", "they've", 'this', 'those', 'through', 'to', 'too', 'under', 'until', 'up', 'very', 'was',
    "wasn't", 'we', "we'd", "we'll", "we're", "we've", 'were', "weren't", 'what', "what's", 'when', "when's",
    'where', "where's", 'which', 'while', 'who', "who's", 'whom', 'why', "why's", 'with', "won't", 'would',
    "wouldn't", 'you', "you'd", "you'll", "you're", "you've", 'your', 'yours', 'yourself', 'yourselves',
    'http', 'https', 'com', 'twitter', 'reddit', 'sub', 'user', 'amp', 'rt'
])

# Common Emoji Map for Sentiment Normalization
EMOJI_MAP = {
    '😊': ' happy ', '😃': ' happy ', '😄': ' happy ', '😍': ' love ', '🥰': ' love ',
    '❤️': ' love ', '👍': ' good ', '🔥': ' awesome ', '✨': ' great ', '🎉': ' celebrate ',
    '😭': ' sad ', '😢': ' sad ', '😡': ' angry ', '🤬': ' angry ', '💔': ' heartbroken ',
    '👎': ' bad ', '💩': ' terrible ', '🤮': ' disgusting ', '🤡': ' foolish '
}

class TextRequest(BaseModel):
    comment_id: Optional[str] = ""
    author: Optional[str] = "anonymous"
    subreddit: Optional[str] = "general"
    body: str
    created_utc: Optional[float] = 0.0

class SentimentResponse(BaseModel):
    comment_id: str
    author: str
    subreddit: str
    body: str
    cleaned_body: str
    filtered_words: List[str]
    word_cloud_text: str
    sentiment_score: float
    sentiment_label: str

def preprocess_text(text: str) -> tuple[str, List[str]]:
    """Clean text, normalize emojis, remove stopwords, and return cleaned text + token list."""
    if not text:
        return "", []
    
    # 1. Emoji Handling
    for emoji_char, replacement in EMOJI_MAP.items():
        text = text.replace(emoji_char, replacement)
    
    # 2. Remove URLs and User Mentions
    text = re.sub(r'http[s]?://\S+', '', text)
    text = re.sub(r'@\w+', '', text)
    
    # 3. Clean special characters & normalize spaces
    cleaned = re.sub(r'[^a-zA-Z\s]', ' ', text).lower()
    cleaned = re.sub(r'\s+', ' ', cleaned).strip()
    
    # 4. Tokenize & Stopwords Filter
    tokens = [w for w in cleaned.split() if len(w) > 2 and w not in STOPWORDS]
    
    return cleaned, tokens

def analyze_sentiment(text: str) -> tuple[float, str]:
    """Calculate VADER sentiment score & label."""
    if not text.strip():
        return 0.0, "NEUTRAL"
    
    scores = vader.polarity_scores(text)
    compound = scores['compound']
    
    if compound >= 0.05:
        label = "POSITIVE"
    elif compound <= -0.05:
        label = "NEGATIVE"
    else:
        label = "NEUTRAL"
        
    return compound, label

@app.get("/health")
def health_check():
    return {
        "status": "healthy",
        "service": "NLP Sentiment Analysis API",
        "version": "1.0.0",
        "engine": "VADER + Custom Preprocessor"
    }

@app.get("/metrics")
def metrics():
    """Prometheus metrics endpoint for pipeline observability."""
    return Response(
        content=generate_latest(REGISTRY),
        media_type="text/plain; version=0.0.4",
    )

@app.post("/predict", response_model=SentimentResponse)
def predict_sentiment(req: TextRequest):
    start_time = time.time()
    try:
        cleaned, tokens = preprocess_text(req.body)
        score, label = analyze_sentiment(cleaned if cleaned else req.body)

        word_cloud_str = f"[{', '.join(tokens[:15])}]"

        # Record metrics
        subreddit = req.subreddit or "general"
        SENTIMENT_SCORE.labels(subreddit=subreddit).set(score)
        SENTIMENT_LABEL_COUNT.labels(label=label).inc()
        SENTIMENT_REQUESTS.labels(endpoint="/predict", status="200").inc()

        return SentimentResponse(
            comment_id=req.comment_id or "unknown",
            author=req.author or "anonymous",
            subreddit=subreddit,
            body=req.body,
            cleaned_body=cleaned,
            filtered_words=tokens,
            word_cloud_text=word_cloud_str,
            sentiment_score=round(score, 4),
            sentiment_label=label
        )
    except Exception:
        SENTIMENT_REQUESTS.labels(endpoint="/predict", status="500").inc()
        raise
    finally:
        duration = time.time() - start_time
        SENTIMENT_DURATION.labels(endpoint="/predict").observe(duration)

@app.post("/batch_predict", response_model=List[SentimentResponse])
def batch_predict(requests: List[TextRequest]):
    start_time = time.time()
    try:
        results = []
        for item in requests:
            results.append(predict_sentiment(item))
        SENTIMENT_REQUESTS.labels(endpoint="/batch_predict", status="200").inc()
        return results
    except Exception:
        SENTIMENT_REQUESTS.labels(endpoint="/batch_predict", status="500").inc()
        raise
    finally:
        duration = time.time() - start_time
        SENTIMENT_DURATION.labels(endpoint="/batch_predict").observe(duration)

if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8000)
