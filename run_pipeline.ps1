# Real-Time Sentiment Analysis Pipeline
# Start full pipeline: Docker stack -> Producer -> Spark -> Dashboard
#
# Usage:
#   .\run_pipeline.ps1                # start everything with simulated data
#   .\run_pipeline.ps1 -Reddit        # start with Reddit live stream
#   .\run_pipeline.ps1 -Keyword "AI"  # filter Reddit stream by keyword

param(
    [switch]$Reddit,
    [string]$Keyword = "",
    [string]$Subreddit = "all"
)

$ROOT = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $ROOT

# ──────────────────────────────────────────────
# 1. DOCKER STACK
# ──────────────────────────────────────────────
Write-Host "=== Bước 1: Khởi động Docker stack ===" -ForegroundColor Cyan

# 1a. Kafka SCRAM bootstrap (P0 — SECURITY-CONTRACT). Stage 1 writes the JAAS
#     + client config files BEFORE the broker boots (the broker refuses to start
#     without a JAAS file on a fresh clone).
if (Test-Path "kafka-ssl/kafka_jaas.conf") {
    Write-Host "  Kafka SCRAM JAAS đã có sẵn (kafka-ssl/)" -ForegroundColor Green
} else {
    Write-Host "  Bootstrap Kafka SCRAM config (JAAS + client env)..." -ForegroundColor Yellow
    bash ./scripts/bootstrap_kafka_security.sh
}

docker compose up -d 2>&1 | Out-Null
Write-Host "  Đang đợi services ready..." -ForegroundColor Yellow

# 1b. Kafka SCRAM users (admin/client) — via ZooKeeper, so it needs no broker
#     auth and the broker already has its JAAS file from step 1a.
bash ./scripts/bootstrap_kafka_security.sh --users

# Load broker-created credentials (kafka-ssl/../.env.kafka) if present
if (Test-Path ".env.kafka") {
    Get-Content ".env.kafka" | ForEach-Object {
        if ($_ -match "^\s*([A-Z0-9_]+)\s*=\s*(.+)\s*$") {
            Set-Item -Path "env:$($matches[1])" -Value $matches[2]
        }
    }
}

# Wait for ES (auth on by default: health via app creds if set)
Write-Host "  Đợi Elasticsearch..." -NoNewline
$esAuth = ""
if ($env:ES_PASSWORD) {
    $pair = "${env:ES_USERNAME}:$env:ES_PASSWORD"
    $esAuth = "Basic $([Convert]::ToBase64String([Text.Encoding]::ASCII.GetBytes($pair)))"
}
$maxWait = 60
while ($maxWait -gt 0) {
    try {
        $headers = @{}
        if ($esAuth) { $headers["Authorization"] = $esAuth }
        $r = Invoke-WebRequest -Uri "http://localhost:9200/_cluster/health" -Headers $headers -TimeoutSec 3 -UseBasicParsing
        if ($r.Content -match "yellow|green") {
            Write-Host " OK" -ForegroundColor Green
            break
        }
    } catch {}
    Start-Sleep -Seconds 3
    $maxWait -= 3
    Write-Host "." -NoNewline
}
if ($maxWait -le 0) { Write-Host " FAILED" -ForegroundColor Red; exit 1 }

# Create ES index mapping
Write-Host "  Cấu hình ES index..." -NoNewline
python -c "
import json, urllib.request
try:
    req = urllib.request.Request('http://localhost:9200/reddit_sentiment_index', method='DELETE')
    urllib.request.urlopen(req)
except: pass
d = json.dumps({'mappings':{'properties':{'timestamp':{'type':'date','format':'yyyy-MM-dd HH:mm:ss||epoch_millis'},'sentiment_label':{'type':'keyword'},'subreddit':{'type':'keyword'},'author':{'type':'keyword'},'body':{'type':'text'},'comment_id':{'type':'keyword'},'sentiment_score':{'type':'float'}}}})
req = urllib.request.Request('http://localhost:9200/reddit_sentiment_index', data=d.encode(), headers={'Content-Type':'application/json'}, method='PUT')
urllib.request.urlopen(req)
print('OK')
" 2>&1
Write-Host " OK" -ForegroundColor Green

# ──────────────────────────────────────────────
# 2. DATA PRODUCER
# ──────────────────────────────────────────────
if ($Reddit) {
    Write-Host "=== Bước 2: Reddit Producer ===" -ForegroundColor Cyan
    if (-not $env:REDDIT_CLIENT_ID) {
        Write-Host "  Lỗi: Cần set REDDIT_CLIENT_ID và REDDIT_CLIENT_SECRET" -ForegroundColor Red
        exit 1
    }
    $env:SUBREDDIT_NAME = $Subreddit
    $env:SEARCH_KEYWORD = $Keyword
    Start-Process powershell -ArgumentList "-NoExit -Command python src/producers/reddit_producer.py" -WindowStyle Minimized
    Write-Host "  Reddit producer đã chạy (subreddit=$Subreddit, keyword=$Keyword)" -ForegroundColor Green
} else {
    Write-Host "=== Bước 2: Simulated Producer ===" -ForegroundColor Cyan
    $env:USE_AVRO = "0"
    Start-Process powershell -ArgumentList "-NoExit -Command `$env:KAFKA_SERVERS='localhost:9092'; python src/producers/simulated_producer.py" -WindowStyle Minimized
    Write-Host "  Simulated producer đã chạy (Sentiment140 dataset)" -ForegroundColor Green
}

# ──────────────────────────────────────────────
# 3. SPARK PROCESSOR
# ──────────────────────────────────────────────
Write-Host "=== Bước 3: Spark Streaming Job ===" -ForegroundColor Cyan

# Copy src/ + nlp/ so package imports resolve on the master
docker exec spark-master mkdir -p /opt/bitnami/spark/jobs 2>$null
docker cp "$ROOT/src" spark-master:/opt/bitnami/spark/jobs/src
docker cp "$ROOT/nlp" spark-master:/opt/bitnami/spark/jobs/nlp

# Submit spark job (detached). Client mode → driver IS the spark-submit process,
# so `docker exec -e` env vars reach the driver's os.getenv (Kafka SASL + ES creds);
# executors get theirs via spark.executorEnv below.
docker exec -d `
    -e PYSPARK_PYTHON=python3 `
    -e KAFKA_SASL_USERNAME=$env:KAFKA_SASL_USERNAME `
    -e KAFKA_SASL_PASSWORD=$env:KAFKA_SASL_PASSWORD `
    -e KAFKA_SASL_MECHANISM=$env:KAFKA_SASL_MECHANISM `
    -e KAFKA_SECURITY_PROTOCOL=$env:KAFKA_SECURITY_PROTOCOL `
    -e ES_USERNAME=$env:ES_USERNAME `
    -e ES_PASSWORD=$env:ES_PASSWORD `
    spark-master /spark/bin/spark-submit `
    --master spark://spark-master:7077 `
    --packages org.apache.spark:spark-sql-kafka-0-10_2.12:3.4.1,org.elasticsearch:elasticsearch-spark-30_2.12:8.12.0 `
    --conf spark.es.nodes=elasticsearch --conf spark.es.port=9200 `
    --conf spark.es.nodes.wan.only=true --conf spark.es.mapping.id=comment_id `
    --conf "spark.es.net.http.auth.user=$env:ES_USERNAME" `
    --conf "spark.es.net.http.auth.pass=$env:ES_PASSWORD" `
    --conf spark.pyspark.python=python3 `
    --conf spark.executorEnv.NLP_ENDPOINT=http://localhost:8000 `
    --conf spark.executorEnv.NLP_BATCH_SIZE=100 `
    --conf "spark.executorEnv.KAFKA_SASL_USERNAME=$env:KAFKA_SASL_USERNAME" `
    --conf "spark.executorEnv.KAFKA_SASL_PASSWORD=$env:KAFKA_SASL_PASSWORD" `
    --conf "spark.executorEnv.KAFKA_SASL_MECHANISM=$env:KAFKA_SASL_MECHANISM" `
    --conf "spark.executorEnv.KAFKA_SECURITY_PROTOCOL=$env:KAFKA_SECURITY_PROTOCOL" `
    --conf "spark.executorEnv.ES_USERNAME=$env:ES_USERNAME" `
    --conf "spark.executorEnv.ES_PASSWORD=$env:ES_PASSWORD" `
    --driver-memory 1g --executor-memory 1g --total-executor-cores 1 `
    /opt/bitnami/spark/jobs/src/processing/spark_processor.py

Write-Host "  Spark job đã submit, đợi khởi tạo..." -ForegroundColor Yellow
Start-Sleep -Seconds 10

# ──────────────────────────────────────────────
# 4. DASHBOARD SERVER
# ──────────────────────────────────────────────
Write-Host "=== Bước 4: React Dashboard ===" -ForegroundColor Cyan
Write-Host "  Build frontend..." -ForegroundColor Yellow
Set-Location "$ROOT/src/dashboard/frontend"
npm run build 2>&1 | Out-Null
Set-Location $ROOT

$env:ES_URL = "http://localhost:9200"
Start-Process powershell -ArgumentList "-NoExit -Command `$env:ES_URL='http://localhost:9200'; `$env:ES_USERNAME='$env:ES_USERNAME'; `$env:ES_PASSWORD='$env:ES_PASSWORD'; python src/dashboard/realtime_server.py" -WindowStyle Normal

Write-Host ""
Write-Host "╔══════════════════════════════════════════════╗" -ForegroundColor Green
Write-Host "║  PIPELINE ĐÃ KHỞI ĐỘNG                       ║" -ForegroundColor Green
Write-Host "╠══════════════════════════════════════════════╣" -ForegroundColor Green
Write-Host "║  Dashboard : http://localhost:8008           ║" -ForegroundColor Green
Write-Host "║  ES API    : http://localhost:9200           ║" -ForegroundColor Green
Write-Host "║  Spark UI  : http://localhost:8080           ║" -ForegroundColor Green
Write-Host "╠══════════════════════════════════════════════╣" -ForegroundColor Green
Write-Host "║  API endpoints:                              ║" -ForegroundColor Green
Write-Host "║  GET /api/stats?range=1h                    ║" -ForegroundColor Green
Write-Host "║  GET /api/comments?limit=10                 ║" -ForegroundColor Green
Write-Host "║  GET /api/search?q=keyword                  ║" -ForegroundColor Green
Write-Host "║  GET /api/scores?range=1h                   ║" -ForegroundColor Green
Write-Host "╚══════════════════════════════════════════════╝" -ForegroundColor Green
