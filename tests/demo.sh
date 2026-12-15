#!/bin/bash
# Shows each part of Lab 2 on the running system and prints the results.
#
#   bash tests/demo.sh | tee docs/lab2-sample-output.txt
#
# It buys one copy of book 1 and adds it back, so the stock is unchanged.

URL=http://127.0.0.1:5000

# Print a request, then its status, who answered it, and the JSON answer
show() {
    echo
    echo "\$ curl $*"
    curl -s -i "$@" | tr -d '\r' | grep -E '^(HTTP|X-Served-By|[[{])'
}

title() {
    echo
    echo "=== $* ==="
}

echo "BAZAR.COM LAB 2 - SAMPLE OUTPUT ($(date '+%Y-%m-%d %H:%M'))"

title "Running containers"
docker compose ps --format "table {{.Service}}\t{{.Status}}"

title "Round robin: searches alternate between the catalogs"
show "$URL/search/distributed%20systems"
show "$URL/search/undergraduate%20school"

title "Reading twice: the second answer comes from the cache"
show "$URL/info/1"
show "$URL/info/1"

title "Purchase: stock falls by 1 and the cached copy is invalidated"
show -X POST "$URL/purchase/1"
show "$URL/info/1"

title "Catalog update: adds the copy back and invalidates again"
show -X PUT -H "Content-Type: application/json" -d '{"quantity_change": 1}' "$URL/update/1"
show "$URL/info/1"

title "Errors"
show "$URL/info/99"

title "State of the replicas and the cache"
show "$URL/replicas"
show "$URL/cache/stats"

for service in frontend catalog-1 catalog-2 order-1 order-2; do
    title "Newest log lines: $service"
    docker compose logs --no-log-prefix "$service" | grep -v '/health' | tail -n 8
done
