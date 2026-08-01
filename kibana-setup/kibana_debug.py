import urllib.request
import json

HDRS = {'kbn-xsrf': 'true', 'Content-Type': 'application/json'}

# Check degraded plugins
r = urllib.request.urlopen('http://kibana:5601/api/status', timeout=10)
d = json.loads(r.read())
overall = d['status']['overall']
print(f'Kibana overall: {overall["level"]} - {overall.get("summary","")}')

# List dashboards  
r = urllib.request.urlopen('http://kibana:5601/api/saved_objects/_find?type=dashboard', headers=HDRS, timeout=10)
d = json.loads(r.read())
for o in d.get('saved_objects', []):
    print(f'Dashboard found: {o["id"]} - {o["attributes"].get("title","?")}')

# List lenses
r = urllib.request.urlopen('http://kibana:5601/api/saved_objects/_find?type=lens', headers=HDRS, timeout=10)
d = json.loads(r.read())
for o in d.get('saved_objects', []):
    title = o['attributes'].get('title','?')
    refs = [r['type']+'/'+r['id'] for r in o.get('references',[])]
    print(f'Lens found: {o["id"]} - {title} refs={refs}')
