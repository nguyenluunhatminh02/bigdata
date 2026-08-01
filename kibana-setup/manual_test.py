import urllib.request
import json

def api(method, path, data=None):
    body = json.dumps(data).encode() if data else None
    req = urllib.request.Request(f'http://kibana:5601{path}', data=body, headers={'kbn-xsrf': 'true', 'Content-Type': 'application/json'}, method=method)
    try:
        resp = urllib.request.urlopen(req, timeout=10)
        return json.loads(resp.read())
    except urllib.error.HTTPError as e:
        r = e.read().decode()[:200]
        return f'HTTP {e.code}: {r}'

# 1. Check ES directly
print('=== ES count ===')
r = api('GET', '/api/saved_objects/_find?type=index-pattern')
print(json.dumps(r, indent=2)[:300])

print('\n=== Check dashboards ===')
r = api('GET', '/api/saved_objects/_find?type=dashboard')
print(json.dumps(r, indent=2)[:300])

print('\n=== Check lenses ===')
r = api('GET', '/api/saved_objects/_find?type=lens')
print(json.dumps(r, indent=2)[:500])

print('\n=== DONE ===')
