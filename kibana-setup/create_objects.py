import urllib.request
import json

KIBANA = 'http://localhost:5601'
HDRS = {'kbn-xsrf': 'true'}

dv_id = '3883a4c3-f754-419a-95e2-0d9dfbbea148'

# Try the import API which accepts NDJSON
line1 = json.dumps({'type': 'lens', 'id': 'sentiment-donut', 'attributes': {
    'title': 'Sentiment Distribution', 'visualizationType': 'lnsPie',
    'state': {
        'visualization': {'shape': 'donut', 'layers': [{'layerId': 'l1', 'primaryGroups': ['g1'], 'metrics': ['m1'], 'numberDisplay': 'percent', 'categoryDisplay': 'default', 'legendDisplay': 'show'}]},
        'query': {'query': '', 'language': 'kuery'}, 'filters': [],
        'datasourceStates': {'formBased': {'layers': {'l1': {
            'columnOrder': ['m1', 'g1'],
            'columns': {'m1': {'sourceField': 'sentiment_label.keyword', 'operationType': 'count', 'dataType': 'number', 'isBucketed': False, 'label': 'Count'}, 'g1': {'sourceField': 'sentiment_label.keyword', 'operationType': 'terms', 'dataType': 'string', 'isBucketed': True, 'params': {'size': 5, 'orderBy': {'type': 'column', 'columnId': 'm1'}, 'orderDirection': 'desc'}}}
        }}}}
    }
}})

line2 = json.dumps({'type': 'lens', 'id': 'sentiment-timeline', 'attributes': {
    'title': 'Sentiment Timeline', 'visualizationType': 'lnsXY',
    'state': {
        'visualization': {'legend': {'isVisible': True, 'position': 'right'}, 'valueLabels': 'hide', 'fittingFunction': 'Carry', 'preferredSeriesType': 'line', 'layers': [{'layerId': 'l1', 'accessors': ['m1'], 'position': 'top', 'seriesType': 'line', 'showGridlines': False, 'splitAccessor': 'm1_split', 'xAccessor': 'x1'}]},
        'query': {'query': '', 'language': 'kuery'}, 'filters': [],
        'datasourceStates': {'formBased': {'layers': {'l1': {
            'columnOrder': ['x1', 'm1', 'm1_split'],
            'columns': {'x1': {'sourceField': 'timestamp', 'operationType': 'date_histogram', 'dataType': 'date', 'isBucketed': True, 'params': {'interval': 'auto', 'includeEmptyRows': True}}, 'm1': {'sourceField': 'timestamp', 'operationType': 'count', 'dataType': 'number', 'isBucketed': False, 'label': 'Count'}, 'm1_split': {'sourceField': 'sentiment_label.keyword', 'operationType': 'terms', 'dataType': 'string', 'isBucketed': True, 'params': {'size': 5, 'orderBy': {'type': 'alphabetical'}, 'orderDirection': 'asc'}}}
        }}}}
    }
}})

line3 = json.dumps({'type': 'dashboard', 'id': 'sentiment-dashboard', 'attributes': {
    'title': 'Real-Time Sentiment Monitor', 'hits': 0, 'description': '',
    'panelsJSON': json.dumps([
        {'version': '8.12.0', 'gridData': {'x': 0, 'y': 0, 'w': 24, 'h': 15, 'i': '1'}, 'panelIndex': '1', 'embeddableConfig': {}, 'panelRefName': 'panel_0'},
        {'version': '8.12.0', 'gridData': {'x': 24, 'y': 0, 'w': 24, 'h': 15, 'i': '2'}, 'panelIndex': '2', 'embeddableConfig': {}, 'panelRefName': 'panel_1'}
    ]),
    'optionsJSON': json.dumps({'useMargins': True, 'syncColors': False}),
    'version': 1, 'timeRestore': False,
    'kibanaSavedObjectMeta': {'searchSourceJSON': json.dumps({'query': {'query': '', 'language': 'kuery'}, 'filter': []})}
}, 'references': [
    {'name': 'panel_0', 'type': 'lens', 'id': 'sentiment-donut'},
    {'name': 'panel_1', 'type': 'lens', 'id': 'sentiment-timeline'}
]})

# Use NDJSON format for import
ndjson_body = line1 + '\n' + line2 + '\n' + line3

req = urllib.request.Request(
    f'{KIBANA}/api/saved_objects/_import?overwrite=true',
    data=ndjson_body.encode('utf-8'),
    headers={
        'kbn-xsrf': 'true',
        'Content-Type': 'application/json'
    },
    method='POST'
)

try:
    resp = urllib.request.urlopen(req, timeout=15)
    result = json.loads(resp.read().decode())
    successes = result.get('successCount', 0)
    errors = result.get('errors', [])
    print(f'Successfully imported: {successes} objects')
    for err in errors:
        print(f'Error: {err.get("type")}/{err.get("id")}: {err.get("error", {}).get("message", "unknown")}')
except urllib.error.HTTPError as e:
    print(f'HTTP {e.code}: {e.read().decode()[:500]}')
except Exception as e:
    print(f'Error: {e}')
