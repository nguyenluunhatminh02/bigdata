"""
Benchmark Runner – Real-Time Sentiment Pipeline Performance Test

Runs the full pipeline (simulated_producer → Kafka → Spark → ES + HDFS)
under controlled conditions and measures throughput, latency, and resource usage.

Usage:
    python scripts/benchmark_runner.py                    # default: 2 minutes
    python scripts/benchmark_runner.py --duration 300     # 5 minutes
    python scripts/benchmark_runner.py --intervals 1,5,10 # test specific intervals
    python scripts/benchmark_runner.py --compare          # compare all intervals
"""

import argparse
import csv
import json
import os
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Optional

try:
    from kafka import KafkaProducer, KafkaConsumer
    from kafka.errors import KafkaError
except ImportError:
    print("❌ kafka-python not installed. Run: pip install kafka-python")
    sys.exit(1)

try:
    from elasticsearch import Elasticsearch
except ImportError:
    print("❌ elasticsearch not installed. Run: pip install elasticsearch")
    sys.exit(1)

# =============================================================================
# Configuration
# =============================================================================
KAFKA_BOOTSTRAP = os.getenv("KAFKA_SERVERS", "localhost:9092")
KAFKA_TOPIC     = os.getenv("KAFKA_TOPIC", "social-media-topic")
ES_HOST         = os.getenv("ES_HOST", "localhost")
ES_PORT         = os.getenv("ES_PORT", "9200")
ES_INDEX        = os.getenv("ES_INDEX", "reddit_sentiment_index")
DATA_FILE       = os.getenv("DATA_FILE", "data/sentiment140.csv")

# =============================================================================
# Data Classes
# =============================================================================
@dataclass
class BenchmarkResult:
    interval: float
    duration: int
    total_sent: int = 0
    total_received: int = 0
    send_errors: int = 0
    es_errors: int = 0
    es_doc_count_start: int = 0
    es_doc_count_end: int = 0
    start_time: float = 0.0
    end_time: float = 0.0
    send_rates: list = field(default_factory=list)
    latencies: list = field(default_factory=list)

    @property
    def elapsed(self) -> float:
        return self.end_time - self.start_time

    @property
    def avg_send_rate(self) -> float:
        return self.total_sent / self.elapsed if self.elapsed > 0 else 0

    @property
    def avg_latency(self) -> float:
        return sum(self.latencies) / len(self.latencies) if self.latencies else 0

    @property
    def p99_latency(self) -> float:
        if not self.latencies:
            return 0
        sorted_lat = sorted(self.latencies)
        idx = int(len(sorted_lat) * 0.99)
        return sorted_lat[min(idx, len(sorted_lat) - 1)]

    @property
    def es_throughput(self) -> float:
        docs_written = self.es_doc_count_end - self.es_doc_count_start
        return docs_written / self.elapsed if self.elapsed > 0 else 0

    @property
    def data_loss_pct(self) -> float:
        if self.total_sent == 0:
            return 0
        return ((self.total_sent - self.es_throughput * self.elapsed) / self.total_sent) * 100

    def to_dict(self) -> dict:
        return {
            "interval_sec": self.interval,
            "duration_sec": self.duration,
            "total_sent": self.total_sent,
            "es_docs_written": self.es_doc_count_end - self.es_doc_count_start,
            "send_errors": self.send_errors,
            "avg_send_rate": round(self.avg_send_rate, 1),
            "avg_latency_ms": round(self.avg_latency * 1000, 2),
            "p99_latency_ms": round(self.p99_latency * 1000, 2),
            "es_throughput": round(self.es_throughput, 1),
            "data_loss_pct": round(self.data_loss_pct, 2),
        }


# =============================================================================
# Producer Thread
# =============================================================================
def run_producer(interval: float, duration: int, result: BenchmarkResult) -> None:
    """Send records to Kafka at fixed interval, tracking latency."""
    try:
        producer = KafkaProducer(
            bootstrap_servers=KAFKA_BOOTSTRAP,
            value_serializer=lambda v: json.dumps(v).encode("utf-8"),
            acks="all",
            retries=3,
            linger_ms=5,
            batch_size=16384,
        )
    except Exception as exc:
        print(f"  ❌ Producer init failed: {exc}")
        return

    # Load dataset
    rows = []
    try:
        with open(DATA_FILE, encoding="ISO-8859-1") as fh:
            reader = csv.DictReader(fh, fieldnames=["target", "id", "date", "flag", "user", "text"])
            for row in reader:
                if row.get("text", "").strip():
                    rows.append(row)
    except FileNotFoundError:
        print(f"  ❌ Dataset not found: {DATA_FILE}")
        return

    import random
    deadline = time.time() + duration

    while time.time() < deadline:
        row = random.choice(rows)
        data = {
            "comment_id": str(row["id"]),
            "author": str(row["user"]),
            "body": str(row["text"]),
            "created_utc": time.time(),
            "subreddit": "benchmark",
            "collected_at": datetime.now(timezone.utc).isoformat(),
        }

        t0 = time.time()
        try:
            producer.send(KAFKA_TOPIC, value=data).get(timeout=10)
            latency = time.time() - t0
            result.latencies.append(latency)
            result.total_sent += 1
        except KafkaError:
            result.send_errors += 1

        time.sleep(interval)

    producer.flush(timeout=10)
    producer.close()


# =============================================================================
# ES Monitor Thread
# =============================================================================
def monitor_es(result: BenchmarkResult, stop_event: threading.Event) -> None:
    """Poll Elasticsearch doc count every 2 seconds."""
    try:
        es = Elasticsearch(f"http://{ES_HOST}:{ES_PORT}", timeout=5)
        result.es_doc_count_start = _get_doc_count(es)
    except Exception:
        return

    while not stop_event.is_set():
        time.sleep(2)

    try:
        result.es_doc_count_end = _get_doc_count(es)
    except Exception:
        pass


def _get_doc_count(es) -> int:
    try:
        res = es.count(index=ES_INDEX)
        return res["count"]
    except Exception:
        return 0


# =============================================================================
# Benchmark Runner
# =============================================================================
def run_benchmark(interval: float, duration: int) -> BenchmarkResult:
    """Run a single benchmark with given send interval."""
    print(f"\n{'='*60}")
    print(f"  🏁 Benchmark: interval={interval}s, duration={duration}s")
    print(f"{'='*60}")

    result = BenchmarkResult(interval=interval, duration=duration)
    stop_event = threading.Event()

    # Start producer + ES monitor
    producer_thread = threading.Thread(
        target=run_producer, args=(interval, duration, result), daemon=True
    )
    es_thread = threading.Thread(
        target=monitor_es, args=(result, stop_event), daemon=True
    )

    result.start_time = time.time()
    producer_thread.start()
    es_thread.start()

    # Progress bar
    while producer_thread.is_alive():
        elapsed = time.time() - result.start_time
        pct = min(elapsed / duration * 100, 100)
        bar_len = 40
        filled = int(bar_len * pct / 100)
        bar = "█" * filled + "░" * (bar_len - filled)
        print(f"\r  [{bar}] {pct:.0f}% | sent={result.total_sent} | errors={result.send_errors}", end="", flush=True)
        time.sleep(1)

    producer_thread.join(timeout=5)
    stop_event.set()
    es_thread.join(timeout=5)
    result.end_time = time.time()

    print()  # newline after progress bar

    # Print results
    d = result.to_dict()
    print(f"\n  📊 Results:")
    print(f"  {'─'*50}")
    print(f"  Total sent:         {d['total_sent']:,} messages")
    print(f"  Send errors:        {d['send_errors']}")
    print(f"  Avg send rate:      {d['avg_send_rate']:.1f} msg/sec")
    print(f"  Avg latency:        {d['avg_latency_ms']:.2f} ms")
    print(f"  P99 latency:        {d['p99_latency_ms']:.2f} ms")
    print(f"  ES docs written:    {d['es_docs_written']:,}")
    print(f"  ES throughput:      {d['es_throughput']:.1f} docs/sec")
    print(f"  {'─'*50}")

    return result


def compare_benchmarks(intervals: list, duration: int) -> list:
    """Run benchmarks at multiple intervals and compare."""
    results = []
    for interval in intervals:
        result = run_benchmark(interval, duration)
        results.append(result)
        time.sleep(5)  # cooldown between runs

    # Print comparison table
    print(f"\n{'='*80}")
    print(f"  📊 BENCHMARK COMPARISON TABLE")
    print(f"{'='*80}")
    print(f"  {'Interval':<10} {'Rate':<12} {'Avg Lat':<12} {'P99 Lat':<12} {'ES Rate':<12} {'Loss%':<10}")
    print(f"  {'─'*68}")

    for r in results:
        d = r.to_dict()
        print(
            f"  {d['interval_sec']:<10} "
            f"{d['avg_send_rate']:<12.1f} "
            f"{d['avg_latency_ms']:<12.2f} "
            f"{d['p99_latency_ms']:<12.2f} "
            f"{d['es_throughput']:<12.1f} "
            f"{d['data_loss_pct']:<10.2f}"
        )

    print(f"  {'─'*68}")
    print()

    # Determine optimal
    best = min(results, key=lambda r: r.avg_latency if r.data_loss_pct < 1 else float("inf"))
    print(f"  🏆 Optimal: {best.interval}s interval "
          f"({best.avg_send_rate:.0f} msg/s, {best.avg_latency_ms:.1f}ms latency)")

    return results


# =============================================================================
# CLI
# =============================================================================
def main():
    parser = argparse.ArgumentParser(description="Benchmark the sentiment pipeline")
    parser.add_argument("--duration", type=int, default=120, help="Test duration in seconds (default: 120)")
    parser.add_argument("--intervals", type=str, default="1,5,10,30",
                        help="Comma-separated send intervals to test (default: 1,5,10,30)")
    parser.add_argument("--compare", action="store_true", help="Run comparison across all intervals")
    parser.add_argument("--output", type=str, help="Save results to JSON file")
    args = parser.parse_args()

    intervals = [float(x.strip()) for x in args.intervals.split(",")]

    print("╔══════════════════════════════════════════════════════════════╗")
    print("║     🏁  Sentiment Pipeline Benchmark Runner               ║")
    print("╚══════════════════════════════════════════════════════════════╝")

    if args.compare or len(intervals) > 1:
        results = compare_benchmarks(intervals, args.duration)
    else:
        results = [run_benchmark(intervals[0], args.duration)]

    if args.output:
        output = [r.to_dict() for r in results]
        with open(args.output, "w") as f:
            json.dump(output, f, indent=2)
        print(f"\n  💾 Results saved to {args.output}")

    print("\n  ✅ Benchmark complete!")


if __name__ == "__main__":
    main()
