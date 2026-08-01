import urllib.request, json

# Check ES mapping
resp = urllib.request.urlopen('http://localhost:9200/reddit_sentiment_index/_mapping', timeout=10)
m = json.loads(resp.read())
props = m['reddit_sentiment_index']['mappings']['properties']
for k, v in props.items():
    print(f'{k}: {v["type"]}')

# Check a sample timestamp
resp = urllib.request.urlopen('http://localhost:9200/reddit_sentiment_index/_search?size=1', timeout=10)
d = json.loads(resp.read())
src = d['hits']['hits'][0]['_source']
print(f'\nSample timestamp: {repr(src["timestamp"])}')
print(f'Sentiment: {src["sentiment_label"]}')

# Check count
print(f'\nTotal docs: {d["hits"]["total"]["value"]}')
