import urllib.request
import json

KIBANA_URL = 'http://localhost:5601'
HEADERS = {'kbn-xsrf': 'true', 'Content-Type': 'application/json'}

data_view_id = '3883a4c3-f754-419a-95e2-0d9dfbbea148'

donut_vis = {
    'type': 'lens',
    'id': 'sentiment-donut',
    'attributes': {
        'title': 'Sentiment Distribution',
        'visualizationType': 'lnsPie',
        'state': {
            'visualization': {
                'shape': 'donut',
                'layers': [{
                    'layerId': 'layer1',
                    'primaryGroups': ['1e175660-d25b-4560-b80a-9f5a690e1b20'],
                    'metrics': ['17f3dd55-3c3c-44ac-9063-7e3ba149c970'],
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
                        'layer1': {
                            'columnOrder': [
                                '17f3dd55-3c3c-44ac-9063-7e3ba149c970',
                                '1e175660-d25b-4560-b80a-9f5a690e1b20'
                            ],
                            'columns': {
                                '17f3dd55-3c3c-44ac-9063-7e3ba149c970': {
                                    'sourceField': 'sentiment_label.keyword',
                                    'operationType': 'count',
                                    'dataType': 'number',
                                    'isBucketed': False,
                                    'label': 'Count'
                                },
                                '1e175660-d25b-4560-b80a-9f5a690e1b20': {
                                    'sourceField': 'sentiment_label.keyword',
                                    'operationType': 'terms',
                                    'dataType': 'string',
                                    'isBucketed': True,
                                    'params': {
                                        'size': 5,
                                        'orderBy': {
                                            'type': 'column',
                                            'columnId': '17f3dd55-3c3c-44ac-9063-7e3ba149c970'
                                        },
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
        'name': 'indexpattern-datasource-current-layer1',
        'type': 'index-pattern',
        'id': 'reddit-sentiment'
    }]
}

timeline_vis = {
    'type': 'lens',
    'id': 'sentiment-timeline',
    'attributes': {
        'title': 'Sentiment Timeline',
        'visualizationType': 'lnsXY',
        'state': {
            'visualization': {
                'legend': {'isVisible': True, 'position': 'right'},
                'valueLabels': 'hide',
                'fittingFunction': 'Carry',
                'axisTitlesVisibilitySettings': {
                    'x': True, 'yLeft': True, 'yRight': True
                },
                'tickLabelsVisibilitySettings': {
                    'x': True, 'yLeft': True, 'yRight': True
                },
                'labelsOrientation': {'x': 0, 'yLeft': 0, 'yRight': 0},
                'gridlinesVisibilitySettings': {
                    'x': True, 'yLeft': True, 'yRight': True
                },
                'preferredSeriesType': 'line',
                'layers': [{
                    'layerId': 'layer1',
                    'accessors': ['d7b1d304-7474-4d46-9a84-d380eac4826f'],
                    'position': 'top',
                    'seriesType': 'line',
                    'showGridlines': False,
                    'splitAccessor': 'd7b1d304-7474-4d46-9a84-d380eac4826f_split',
                    'xAccessor': '4123e843-5d7c-4db0-862f-2147c61e8ec6'
                }]
            },
            'query': {'query': '', 'language': 'kuery'},
            'filters': [],
            'datasourceStates': {
                'formBased': {
                    'layers': {
                        'layer1': {
                            'columnOrder': [
                                '4123e843-5d7c-4db0-862f-2147c61e8ec6',
                                'd7b1d304-7474-4d46-9a84-d380eac4826f',
                                'd7b1d304-7474-4d46-9a84-d380eac4826f_split'
                            ],
                            'columns': {
                                '4123e843-5d7c-4db0-862f-2147c61e8ec6': {
                                    'sourceField': 'timestamp',
                                    'operationType': 'date_histogram',
                                    'dataType': 'date',
                                    'isBucketed': True,
                                    'params': {
                                        'interval': 'auto',
                                        'includeEmptyRows': True
                                    }
                                },
                                'd7b1d304-7474-4d46-9a84-d380eac4826f': {
                                    'sourceField': 'timestamp',
                                    'operationType': 'count',
                                    'dataType': 'number',
                                    'isBucketed': False,
                                    'label': 'Count'
                                },
                                'd7b1d304-7474-4d46-9a84-d380eac4826f_split': {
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
        'name': 'indexpattern-datasource-current-layer1',
        'type': 'index-pattern',
        'id': 'reddit-sentiment'
    }]
}

dashboard = {
    'type': 'dashboard',
    'id': 'sentiment-dashboard',
    'attributes': {
        'title': 'Real-Time Sentiment Monitor',
        'hits': 0,
        'description': 'Real-time social media sentiment monitoring dashboard',
        'panelsJSON': json.dumps([
            {
                'version': '8.12.0',
                'gridData': {'x': 0, 'y': 0, 'w': 24, 'h': 15, 'i': '1'},
                'panelIndex': '1',
                'embeddableConfig': {},
                'panelRefName': 'panel_0'
            },
            {
                'version': '8.12.0',
                'gridData': {'x': 24, 'y': 0, 'w': 24, 'h': 15, 'i': '2'},
                'panelIndex': '2',
                'embeddableConfig': {},
                'panelRefName': 'panel_1'
            }
        ]),
        'optionsJSON': json.dumps({
            'useMargins': True,
            'syncColors': False
        }),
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

objects = [donut_vis, timeline_vis, dashboard]
payload = json.dumps(objects).encode('utf-8')

req = urllib.request.Request(
    f'{KIBANA_URL}/api/saved_objects/_bulk_create?overwrite=true',
    data=payload,
    headers=HEADERS
)
try:
    resp = urllib.request.urlopen(req)
    result = json.loads(resp.read())
    for obj in result.get('saved_objects', []):
        if obj.get('error'):
            print(f'FAIL: {obj["type"]}/{obj["id"]}: {obj["error"]["message"]}')
        else:
            print(f'OK: {obj["type"]}/{obj["id"]}')
except urllib.error.HTTPError as e:
    print(f'HTTP Error: {e.code}')
    print(e.read().decode()[:500])
