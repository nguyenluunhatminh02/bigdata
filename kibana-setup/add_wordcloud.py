import urllib.request
import json

KIBANA = 'http://kibana:5601'
HDRS = {'kbn-xsrf': 'true', 'Content-Type': 'application/json'}

def api(method, path, data=None):
    body = json.dumps(data).encode() if data else None
    req = urllib.request.Request(f'{KIBANA}{path}', data=body, headers=HDRS, method=method)
    for _ in range(3):
        try:
            resp = urllib.request.urlopen(req, timeout=10)
            return json.loads(resp.read())
        except Exception:
            import time; time.sleep(1)
    return {'error': 'failed'}

# Create Word Cloud Lens
wordcloud = {
    'attributes': {
        'title': 'Top Keywords',
        'visualizationType': 'lnsTagcloud',
        'state': {
            'visualization': {
                'layerId': 'l1',
                'valueAccessor': 'm1',
                'tagAccessor': 'g1',
                'maxFontSize': 72,
                'minFontSize': 18,
                'orientation': 'single',
                'showLabel': True
            },
            'query': {'query': '', 'language': 'kuery'},
            'filters': [],
            'datasourceStates': {
                'formBased': {
                    'layers': {
                        'l1': {
                            'columnOrder': ['g1', 'm1'],
                            'columns': {
                                'g1': {
                                    'sourceField': 'word_cloud_text.keyword',
                                    'operationType': 'terms',
                                    'dataType': 'string',
                                    'isBucketed': True,
                                    'params': {
                                        'size': 50,
                                        'orderBy': {'type': 'column', 'columnId': 'm1'},
                                        'orderDirection': 'desc',
                                        'otherBucket': False,
                                        'missingBucket': False
                                    }
                                },
                                'm1': {
                                    'sourceField': 'timestamp',
                                    'operationType': 'count',
                                    'dataType': 'number',
                                    'isBucketed': False,
                                    'label': 'Count'
                                }
                            }
                        }
                    }
                }
            }
        }
    },
    'references': [{
        'name': 'indexpattern-datasource-current-l1',
        'type': 'index-pattern',
        'id': 'reddit-sentiment'
    }]
}

r = api('POST', '/api/saved_objects/lens/sentiment-wordcloud?overwrite=true', wordcloud)
if 'attributes' in r:
    print(f'WordCloud created: {r["id"]}')
else:
    print(f'WordCloud error: {r}')

# Now update dashboard to add word cloud panel
# First get current dashboard
r = api('GET', '/api/saved_objects/dashboard/sentiment-dashboard')
if 'attributes' not in r:
    print(f'Dashboard fetch error: {r}')
    exit(1)

panels = json.loads(r['attributes']['panelsJSON'])
# Add word cloud panel
panels.append({
    'version': '8.12.0',
    'gridData': {'x': 0, 'y': 15, 'w': 48, 'h': 15, 'i': '3'},
    'panelIndex': '3',
    'embeddableConfig': {},
    'panelRefName': 'panel_2'
})

dashboard_update = {
    'attributes': {
        'title': 'Real-Time Sentiment Monitor',
        'hits': 0,
        'description': '',
        'panelsJSON': json.dumps(panels),
        'optionsJSON': '{"useMargins":true,"syncColors":false}',
        'version': 1,
        'timeRestore': False,
        'kibanaSavedObjectMeta': {
            'searchSourceJSON': '{"query":{"query":"","language":"kuery"},"filter":[]}'
        }
    },
    'references': [
        {'name': 'panel_0', 'type': 'lens', 'id': 'sentiment-donut'},
        {'name': 'panel_1', 'type': 'lens', 'id': 'sentiment-timeline'},
        {'name': 'panel_2', 'type': 'lens', 'id': 'sentiment-wordcloud'}
    ]
}

r = api('POST', '/api/saved_objects/dashboard/sentiment-dashboard?overwrite=true', dashboard_update)
if 'attributes' in r:
    print(f'Dashboard updated with Word Cloud')
else:
    print(f'Dashboard update error: {r}')

print(f'\nDashboard: http://localhost:5601/app/dashboards#/view/sentiment-dashboard')
