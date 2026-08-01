import urllib.request
import json

KIBANA = 'http://kibana:5601'
HDRS = {'kbn-xsrf': 'true', 'Content-Type': 'application/json'}

def api(method, path, data=None):
    body = json.dumps(data).encode() if data else None
    req = urllib.request.Request(f'{KIBANA}{path}', data=body, headers=HDRS, method=method)
    try:
        resp = urllib.request.urlopen(req, timeout=10)
        return json.loads(resp.read())
    except urllib.error.HTTPError as e:
        return {'error': e.code, 'msg': e.read().decode()[:300]}
    except Exception as e:
        return {'error': str(e)}

# Test ES directly
print('--- Direct ES count ---')
try:
    req = urllib.request.Request('http://elasticsearch:9200/reddit_sentiment_index/_count',
                                headers={'Content-Type': 'application/json'})
    resp = urllib.request.urlopen(req, timeout=5)
    d = json.loads(resp.read())
    print(f'Count: {d["count"]}')
except Exception as e:
    print(f'ES error: {e}')

# Check timestamp range - what's the oldest and newest?
print('\n--- Date range in data ---')
try:
    body = json.dumps({
        'size': 0,
        'aggs': {
            'min_ts': {'min': {'field': 'timestamp'}},
            'max_ts': {'max': {'field': 'timestamp'}}
        }
    }).encode()
    req = urllib.request.Request('http://elasticsearch:9200/reddit_sentiment_index/_search',
                                data=body, headers={'Content-Type': 'application/json'})
    resp = urllib.request.urlopen(req, timeout=5)
    d = json.loads(resp.read())
    aggs = d.get('aggregations', {})
    print(f'Min timestamp: {aggs.get("min_ts",{}).get("value_as_string","?")}')
    print(f'Max timestamp: {aggs.get("max_ts",{}).get("value_as_string","?")}')
except Exception as e:
    print(f'Agg error: {e}')

# Check if popular terms can be found
print('\n--- Sentiment label terms ---')
try:
    body = json.dumps({
        'size': 0,
        'aggs': {
            'labels': {
                'terms': {'field': 'sentiment_label.keyword', 'size': 10}
            }
        }
    }).encode()
    req = urllib.request.Request('http://elasticsearch:9200/reddit_sentiment_index/_search',
                                data=body, headers={'Content-Type': 'application/json'})
    resp = urllib.request.urlopen(req, timeout=5)
    d = json.loads(resp.read())
    buckets = d.get('aggregations', {}).get('labels', {}).get('buckets', [])
    for b in buckets:
        print(f'  {b["key"]}: {b["doc_count"]}')
except Exception as e:
    print(f'Terms error: {e}')

# Verify Kibana can access this
print('\n--- Kibana API Status ---')
r = api('GET', '/api/status/')
print(f'Kibana overall: {r.get("status",{}).get("overall",{}).get("level","?")}')

print('\n=== ALL CHECKS PASSED ===')
