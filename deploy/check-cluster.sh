#!/bin/bash
# Ask every node in DAVE_NODES, and the router on this computer, whether it answers.
# Usage: DAVE_NODES='[{"id":"<node-id>","name":"<display-name>","url":"http://<ollama-host>:11434"}]' ./deploy/check-cluster.sh
# It reads only. It names nodes by their ID, never by their address, and ends with 1 when one does not answer.

if ! nodes=$(python3 -c '
import json, os
for node in json.loads(os.environ["DAVE_NODES"]):
    print(node["id"], node["url"].rstrip("/"), sep="\t")
' 2>/dev/null) || [ -z "$nodes" ]; then
    echo "DAVE_NODES is not set or names no node. See deploy/README.md." >&2
    exit 2
fi

total=0
healthy=0
while IFS=$'\t' read -r name url; do
    total=$((total + 1))
    if models=$(curl --noproxy '*' -fsS --connect-timeout 3 --max-time 10 "$url/api/tags" 2>/dev/null | python3 -c '
import json, sys
print(", ".join(model["name"] for model in json.load(sys.stdin)["models"]))
' 2>/dev/null); then
        healthy=$((healthy + 1))
        printf '%-20s ONLINE   [%s]\n' "$name" "$models"
    else
        printf '%-20s OFFLINE\n' "$name"
    fi
done <<< "$nodes"

if curl --noproxy '*' -fsS --connect-timeout 2 --max-time 5 http://127.0.0.1:8000/health >/dev/null 2>&1; then
    printf '%-20s ONLINE\n' "router (port 8000)"
else
    printf '%-20s OFFLINE\n' "router (port 8000)"
fi

echo "$healthy of $total nodes answered"
[ "$healthy" -eq "$total" ]
