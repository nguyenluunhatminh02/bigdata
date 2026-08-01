import urllib.request
import json

KIBANA = 'http://localhost:5601'
HDRS = {'kbn-xsrf': 'true', 'Content-Type': 'application/json'}

# Delete all existing data views
try:
    resp = urllib.request.urlopen(urllib.request.Request(f'{KIBANA}/api/data_views', headers=HDRS), timeout=10)
    data_views = json.loads(resp.read())
    for dv in data_views.get('data_view', []):
        dv_id = dv['id']
        try:
            req = urllib.request.Request(f'{KIBANA}/api/data_views/{dv_id}', method='DELETE', headers=HDRS)
            urllib.request.urlopen(req, timeout=10)
            print(f'Deleted data view: {dv_id} ({dv["name"]})')
        except Exception as e:
            print(f'Delete failed: {dv_id}: {e}')
except Exception as e:
    print(f'List failed: {e}')

# Create Data View with explicit time field
payload = json.dumps({
    'data_view': {
        'title': 'reddit_sentiment_index*',
        'name': 'Reddit Sentiment',
        'timeFieldName': 'timestamp'
    }
}).encode('utf-8')

try:
    req = urllib.request.Request(f'{KIBANA}/api/data_views/data_view', data=payload, headers=HDRS, method='POST')
    resp = urllib.request.urlopen(req, timeout=10)
    result = json.loads(resp.read())
    dv_id = result['data_view']['id']
    print(f'Created Data View: {dv_id}')
    
    # Set time field explicitly
    update = json.dumps({'data_view': {'timeFieldName': 'timestamp'}}).encode('utf-8')
    req = urllib.request.Request(f'{KIBANA}/api/data_views/{dv_id}', data=update, headers=HDRS, method='POST')
    resp = urllib.request.urlopen(req, timeout=10)
    print('Time field set to timestamp')
except Exception as e:
    print(f'Create failed: {e}')
