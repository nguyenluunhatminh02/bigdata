#!/bin/sh
# Delete existing data views
IDS=$(curl -s http://kibana:5601/api/data_views -H 'kbn-xsrf: true' | python3 -c 'import sys,json; [print(d["id"]) for d in json.load(sys.stdin).get("data_view",[])]' 2>/dev/null)
for id in $IDS; do
  curl -s -X DELETE "http://kibana:5601/api/data_views/$id" -H 'kbn-xsrf: true'
  echo "Deleted $id"
done

# Create new data view
curl -s -X POST http://kibana:5601/api/data_views/data_view \
  -H 'kbn-xsrf: true' \
  -H 'Content-Type: application/json' \
  -d '{"data_view":{"title":"reddit_sentiment_index*","name":"Reddit Sentiment","timeFieldName":"timestamp"}}'

echo ""
echo "Done!"
