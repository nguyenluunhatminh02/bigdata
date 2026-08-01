#!/bin/sh
KIBANA="http://kibana:5601"
AUTH="-H 'kbn-xsrf: true' -H 'Content-Type: application/json'"

echo "=== Deleting all existing saved objects ==="
for type in "lens" "dashboard" "index-pattern"; do
  for id in $(curl -s "$KIBANA/api/saved_objects/_find?type=$type&per_page=100" -H 'kbn-xsrf: true' | python3 -c "import sys,json; [print(o['id']) for o in json.load(sys.stdin).get('saved_objects',[])]" 2>/dev/null); do
    curl -s -X DELETE "$KIBANA/api/saved_objects/$type/$id" -H 'kbn-xsrf: true' > /dev/null
    echo "Deleted $type/$id"
  done
done

echo ""
echo "=== Creating Data View ==="
curl -s -X POST "$KIBANA/api/saved_objects/index-pattern/reddit-sentiment" \
  -H 'kbn-xsrf: true' \
  -H 'Content-Type: application/json' \
  -d '{"attributes":{"title":"reddit_sentiment_index*","timeFieldName":"timestamp"}}'
echo ""

echo ""
echo "=== Creating Donut Chart ==="
curl -s -X POST "$KIBANA/api/saved_objects/lens/sentiment-donut?overwrite=true" \
  -H 'kbn-xsrf: true' \
  -H 'Content-Type: application/json' \
  -d '{"attributes":{"title":"Sentiment Distribution","visualizationType":"lnsPie","state":{"visualization":{"shape":"donut","layers":[{"layerId":"l1","primaryGroups":["g1"],"metrics":["m1"],"numberDisplay":"percent","categoryDisplay":"default","legendDisplay":"show"}]},"query":{"query":"","language":"kuery"},"filters":[],"datasourceStates":{"formBased":{"layers":{"l1":{"columnOrder":["m1","g1"],"columns":{"m1":{"sourceField":"sentiment_label.keyword","operationType":"count","dataType":"number","isBucketed":false,"label":"Count"},"g1":{"sourceField":"sentiment_label.keyword","operationType":"terms","dataType":"string","isBucketed":true,"params":{"size":5,"orderBy":{"type":"column","columnId":"m1"},"orderDirection":"desc"}}}}}}}}}},"references":[{"name":"indexpattern-datasource-current-l1","type":"index-pattern","id":"reddit-sentiment"}]}'
echo ""

echo ""
echo "=== Creating Timeline ==="
curl -s -X POST "$KIBANA/api/saved_objects/lens/sentiment-timeline?overwrite=true" \
  -H 'kbn-xsrf: true' \
  -H 'Content-Type: application/json' \
  -d '{"attributes":{"title":"Sentiment Timeline","visualizationType":"lnsXY","state":{"visualization":{"legend":{"isVisible":true,"position":"right"},"valueLabels":"hide","fittingFunction":"Carry","preferredSeriesType":"line","layers":[{"layerId":"l1","accessors":["m1"],"position":"top","seriesType":"line","showGridlines":false,"splitAccessor":"m1_split","xAccessor":"x1"}]},"query":{"query":"","language":"kuery"},"filters":[],"datasourceStates":{"formBased":{"layers":{"l1":{"columnOrder":["x1","m1","m1_split"],"columns":{"x1":{"sourceField":"timestamp","operationType":"date_histogram","dataType":"date","isBucketed":true,"params":{"interval":"auto","includeEmptyRows":true}},"m1":{"sourceField":"timestamp","operationType":"count","dataType":"number","isBucketed":false,"label":"Count"},"m1_split":{"sourceField":"sentiment_label.keyword","operationType":"terms","dataType":"string","isBucketed":true,"params":{"size":5,"orderBy":{"type":"alphabetical"},"orderDirection":"asc"}}}}}}}}}},"references":[{"name":"indexpattern-datasource-current-l1","type":"index-pattern","id":"reddit-sentiment"}]}'
echo ""

echo ""
echo "=== Creating Dashboard ==="
curl -s -X POST "$KIBANA/api/saved_objects/dashboard/sentiment-dashboard?overwrite=true" \
  -H 'kbn-xsrf: true' \
  -H 'Content-Type: application/json' \
  -d '{"attributes":{"title":"Real-Time Sentiment Monitor","hits":0,"description":"","panelsJSON":"[{\"version\":\"8.12.0\",\"gridData\":{\"x\":0,\"y\":0,\"w\":24,\"h\":15,\"i\":\"1\"},\"panelIndex\":\"1\",\"embeddableConfig\":{},\"panelRefName\":\"panel_0\"},{\"version\":\"8.12.0\",\"gridData\":{\"x\":24,\"y\":0,\"w\":24,\"h\":15,\"i\":\"2\"},\"panelIndex\":\"2\",\"embeddableConfig\":{},\"panelRefName\":\"panel_1\"}]","optionsJSON":"{\"useMargins\":true,\"syncColors\":false}","version":1,"timeRestore":false,"kibanaSavedObjectMeta":{"searchSourceJSON":"{\"query\":{\"query\":\"\",\"language\":\"kuery\"},\"filter\":[]}"}},"references":[{"name":"panel_0","type":"lens","id":"sentiment-donut"},{"name":"panel_1","type":"lens","id":"sentiment-timeline"}]}'
echo ""

echo ""
echo "=== Done! Dashboard URL ==="
echo "http://localhost:5601/app/dashboards#/view/sentiment-dashboard"
