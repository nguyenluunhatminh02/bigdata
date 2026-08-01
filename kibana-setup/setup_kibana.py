import urllib.request
import json
import sys

KIBANA = 'http://localhost:5601'
HDRS = {'kbn-xsrf': 'true', 'Content-Type': 'application/json'}

def api(method, path, body=None):
    url = f'{KIBANA}{path}'
    data = json.dumps(body).encode() if body else None
    req = urllib.request.Request(url, data=data, headers=HDRS, method=method)
    try:
        resp = urllib.request.urlopen(req, timeout=10)
        return json.loads(resp.read())
    except urllib.error.HTTPError as e:
        return {'error': e.code, 'msg': e.read().decode()[:200]}

# 1. Delete old objects (catch errors so they don't block execution)
for t, i in [('index-pattern', 'reddit-sentiment'), ('lens', 'sentiment-donut'),
             ('lens', 'sentiment-timeline'), ('dashboard', 'sentiment-dashboard')]:
    try:
        r = api('DELETE', f'/api/saved_objects/{t}/{i}')
        print(f'Deleted {t}/{i}: {r}')
    except Exception as e:
        print(f'Delete failed for {t}/{i}: {e}')

# 2. Create Data View
r = api('POST', '/api/saved_objects/index-pattern/reddit-sentiment?overwrite=true', {
    'attributes': {'title': 'reddit_sentiment_index*', 'timeFieldName': 'timestamp'}
})
print(f'Data View: {r}')

# 3. Create Donut Lens
donut = {
    'attributes': {
        'title': 'Sentiment Distribution',
        'visualizationType': 'lnsPie',
        'state': {
            'visualization': {
                'shape': 'donut',
                'layers': [{
                    'layerId': 'l1',
                    'primaryGroups': ['g1'],
                    'metrics': ['m1'],
                    'numberDisplay': 'percent',
                    'categoryDisplay': 'default',
                    'legendDisplay': 'show'
                }]
            },
            'query': {'query': '', 'language': 'kuery'},
            'filters': [],
            'datasourceStates': {
                'formBased': {
                    'layers': {
                        'l1': {
                            'columnOrder': ['m1', 'g1'],
                            'columns': {
                                'm1': {
                                    'sourceField': 'sentiment_label.keyword',
                                    'operationType': 'count',
                                    'dataType': 'number',
                                    'isBucketed': False,
                                    'label': 'Count'
                                },
                                'g1': {
                                    'sourceField': 'sentiment_label.keyword',
                                    'operationType': 'terms',
                                    'dataType': 'string',
                                    'isBucketed': True,
                                    'params': {
                                        'size': 5,
                                        'orderBy': {'type': 'column', 'columnId': 'm1'},
                                        'orderDirection': 'desc'
                                    }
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
r = api('POST', '/api/saved_objects/lens/sentiment-donut?overwrite=true', donut)
print(f'Donut: OK' if 'attributes' in r else f'Donut: {r}')

# 4. Create Timeline Lens
timeline = {
    'attributes': {
        'title': 'Sentiment Timeline',
        'visualizationType': 'lnsXY',
        'state': {
            'visualization': {
                'legend': {'isVisible': True, 'position': 'right'},
                'valueLabels': 'hide',
                'fittingFunction': 'Carry',
                'preferredSeriesType': 'line',
                'layers': [{
                    'layerId': 'l1',
                    'accessors': ['m1'],
                    'position': 'top',
                    'seriesType': 'line',
                    'showGridlines': False,
                    'splitAccessor': 'm1_split',
                    'xAccessor': 'x1'
                }]
            },
            'query': {'query': '', 'language': 'kuery'},
            'filters': [],
            'datasourceStates': {
                'formBased': {
                    'layers': {
                        'l1': {
                            'columnOrder': ['x1', 'm1', 'm1_split'],
                            'columns': {
                                'x1': {
                                    'sourceField': 'timestamp',
                                    'operationType': 'date_histogram',
                                    'dataType': 'date',
                                    'isBucketed': True,
                                    'params': {'interval': 'auto', 'includeEmptyRows': True}
                                },
                                'm1': {
                                    'sourceField': 'timestamp',
                                    'operationType': 'count',
                                    'dataType': 'number',
                                    'isBucketed': False,
                                    'label': 'Count'
                                },
                                'm1_split': {
                                    'sourceField': 'sentiment_label.keyword',
                                    'operationType': 'terms',
                                    'dataType': 'string',
                                    'isBucketed': True,
                                    'params': {
                                        'size': 5,
                                        'orderBy': {'type': 'alphabetical'},
                                        'orderDirection': 'asc'
                                    }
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
r = api('POST', '/api/saved_objects/lens/sentiment-timeline?overwrite=true', timeline)
print(f'Timeline: OK' if 'attributes' in r else f'Timeline: {r}')

# 5. Create Dashboard
dashboard = {
    'attributes': {
        'title': 'Real-Time Sentiment Monitor',
        'hits': 0,
        'description': '',
        'panelsJSON': json.dumps([
            {'version': '8.12.0', 'gridData': {'x': 0, 'y': 0, 'w': 24, 'h': 15, 'i': '1'},
             'panelIndex': '1', 'embeddableConfig': {}, 'panelRefName': 'panel_0'},
            {'version': '8.12.0', 'gridData': {'x': 24, 'y': 0, 'w': 24, 'h': 15, 'i': '2'},
             'panelIndex': '2', 'embeddableConfig': {}, 'panelRefName': 'panel_1'}
        ]),
        'optionsJSON': json.dumps({'useMargins': True, 'syncColors': False}),
        'version': 1,
        'timeRestore': False,
        'kibanaSavedObjectMeta': {
            'searchSourceJSON': json.dumps({
                'query': {'query': '', 'language': 'kuery'},
                'filter': []
            })
        }
    },
    'references': [
        {'name': 'panel_0', 'type': 'lens', 'id': 'sentiment-donut'},
        {'name': 'panel_1', 'type': 'lens', 'id': 'sentiment-timeline'}
    ]
}
r = api('POST', '/api/saved_objects/dashboard/sentiment-dashboard?overwrite=true', dashboard)
print(f'Dashboard: OK' if 'attributes' in r else f'Dashboard: {r}')

print('\n=== Dashboard URL ===')
print('http://localhost:5601/app/dashboards#/view/sentiment-dashboard')
