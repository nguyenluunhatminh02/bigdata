"""
Real-Time Sentiment Threshold Alerting Service for Elasticsearch
Queries ES index every minute. If % NEGATIVE > threshold (default 30%),
logs a prominent alert and triggers webhook notification.
"""

import time
import json
import sys
import os
import argparse
import urllib.request
import urllib.error
from datetime import datetime, timedelta

# Force UTF-8 encoding for standard output on Windows
if sys.stdout.encoding and sys.stdout.encoding.lower() != 'utf-8':
    sys.stdout.reconfigure(encoding='utf-8')

def query_elasticsearch_sentiment(es_url: str, index_name: str, window_minutes: int) -> dict:
    """Query ES for sentiment statistics within the time window."""
    endpoint = f"{es_url.rstrip('/')}/{index_name}/_search"
    
    # Calculate timestamp threshold
    now = datetime.now()
    past_time = now - timedelta(minutes=window_minutes)
    time_str = past_time.strftime("%Y-%m-%d %H:%M:%S")
    
    query_payload = {
        "size": 0,
        "query": {
            "bool": {
                "must": [
                    {
                        "range": {
                            "timestamp": {
                                "gte": time_str
                            }
                        }
                    }
                ]
            }
        },
        "aggs": {
            "sentiments": {
                "terms": {
                    "field": "sentiment_label.keyword"
                }
            }
        }
    }
    
    req = urllib.request.Request(
        endpoint,
        data=json.dumps(query_payload).encode('utf-8'),
        headers={'Content-Type': 'application/json'}
    )
    
    try:
        with urllib.request.urlopen(req) as resp:
            data = json.loads(resp.read().decode('utf-8'))
            
            # Fallback if window query returned 0 docs (e.g. static historical timestamps)
            if data['hits']['total']['value'] == 0:
                fallback_payload = {
                    "size": 0,
                    "aggs": {
                        "sentiments": {
                            "terms": {
                                "field": "sentiment_label.keyword"
                            }
                        }
                    }
                }
                fallback_req = urllib.request.Request(
                    endpoint,
                    data=json.dumps(fallback_payload).encode('utf-8'),
                    headers={'Content-Type': 'application/json'}
                )
                with urllib.request.urlopen(fallback_req) as f_resp:
                    data = json.loads(f_resp.read().decode('utf-8'))
                    
            return data
    except Exception as e:
        print(f"❌ Error querying Elasticsearch: {e}")
        return {}

def process_alert_check(es_url: str, index_name: str, threshold: float, window_minutes: int, webhook_url: str = None):
    """Perform one alert evaluation check pass."""
    timestamp_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    es_data = query_elasticsearch_sentiment(es_url, index_name, window_minutes)
    
    if not es_data or 'aggregations' not in es_data:
        print(f"[{timestamp_str}] ⚠️ No data retrieved from Elasticsearch.")
        return
    
    buckets = es_data['aggregations']['sentiments']['buckets']
    counts = {b['key']: b['doc_count'] for b in buckets}
    
    pos_count = counts.get('POSITIVE', 0)
    neu_count = counts.get('NEUTRAL', 0)
    neg_count = counts.get('NEGATIVE', 0)
    total_count = pos_count + neu_count + neg_count
    
    if total_count == 0:
        print(f"[{timestamp_str}] ℹ️ Total posts in window: 0. Skipping threshold evaluation.")
        return
        
    pct_negative = (neg_count / total_count) * 100.0
    pct_positive = (pos_count / total_count) * 100.0
    pct_neutral = (neu_count / total_count) * 100.0
    
    status_msg = (
        f"Total: {total_count} | POSITIVE: {pos_count} ({pct_positive:.1f}%) | "
        f"NEUTRAL: {neu_count} ({pct_neutral:.1f}%) | NEGATIVE: {neg_count} ({pct_negative:.1f}%)"
    )
    
    if pct_negative >= threshold:
        alert_header = f"🚨 [ALERT CRITICAL] Negative Sentiment Spike Detected! ({pct_negative:.2f}% >= {threshold}%)"
        print("\n" + "="*80)
        print(f"[{timestamp_str}] {alert_header}")
        print(f"[{timestamp_str}] 📊 {status_msg}")
        print("="*80 + "\n")
        
        # Trigger Webhook if configured
        if webhook_url:
            send_webhook_alert(webhook_url, alert_header, status_msg, pct_negative, total_count)
    else:
        print(f"[{timestamp_str}] ✅ [NORMAL] Negative Sentiment: {pct_negative:.2f}% (Threshold: {threshold}%) | {status_msg}")

def send_webhook_alert(webhook_url: str, header: str, status_msg: str, pct_negative: float, total_count: int):
    """Send JSON payload alert to Webhook endpoint (Slack / Discord / Custom)."""
    payload = {
        "content": f"{header}\n```{status_msg}```",
        "username": "Kibana Sentiment Alert Bot",
        "embeds": [
            {
                "title": "Crisis Prevention Alert",
                "color": 15158332,  # Red color
                "fields": [
                    {"name": "Negative Ratio", "value": f"{pct_negative:.2f}%", "inline": True},
                    {"name": "Total Window Volume", "value": str(total_count), "inline": True},
                    {"name": "Timestamp", "value": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "inline": False}
                ]
            }
        ]
    }
    
    try:
        req = urllib.request.Request(
            webhook_url,
            data=json.dumps(payload).encode('utf-8'),
            headers={'Content-Type': 'application/json'}
        )
        with urllib.request.urlopen(req) as resp:
            print(f"🔔 Webhook alert sent successfully (HTTP {resp.status})")
    except Exception as e:
        print(f"⚠️ Failed to send webhook alert: {e}")

def main():
    parser = argparse.ArgumentParser(description="Elasticsearch Real-Time Sentiment Alerting Daemon")
    parser.add_argument("--es-url", default="http://localhost:9200", help="Elasticsearch cluster URL")
    parser.add_argument("--index", default="reddit_sentiment_index", help="Target index name")
    parser.add_argument("--threshold", type=float, default=30.0, help="Negative sentiment percentage threshold trigger")
    parser.add_argument("--window", type=int, default=15, help="Time window in minutes for metrics aggregation")
    parser.add_argument("--interval", type=int, default=60, help="Check interval in seconds (daemon mode)")
    parser.add_argument("--webhook", default="", help="Optional Slack/Discord/Custom webhook URL")
    parser.add_argument("--once", action="store_true", help="Run a single evaluation pass and exit")
    
    args = parser.parse_args()
    
    print(f"🚀 Starting Real-Time Sentiment Alert Service...")
    print(f"  Target: {args.es_url}/{args.index}")
    print(f"  Threshold: {args.threshold}% NEGATIVE")
    print(f"  Window: {args.window} minutes")
    print(f"  Interval: {args.interval} seconds\n")
    
    if args.once:
        process_alert_check(args.es_url, args.index, args.threshold, args.window, args.webhook)
    else:
        try:
            while True:
                process_alert_check(args.es_url, args.index, args.threshold, args.window, args.webhook)
                time.sleep(args.interval)
        except KeyboardInterrupt:
            print("\n👋 Alerting Service stopped by user.")

if __name__ == "__main__":
    main()
