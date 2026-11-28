"""Start live monitoring and verify that every local dashboard panel has data."""

import json
import os
import subprocess
from urllib.parse import urlencode
import webbrowser

from scripts.test_observability_local import ROOT, get, wait_for

URL = "http://localhost:3000/d/scoring-local?orgId=1&from=now-15m&to=now&refresh=5s"
COMPOSE = [
    "docker",
    "compose",
    "-p",
    "scoring-observability-test",
    "-f",
    str(ROOT / "docker-compose.monitoring.yml"),
    "-f",
    str(ROOT / "docker-compose.monitoring-demo.yml"),
    "-f",
    str(ROOT / "docker-compose.monitoring-live.yml"),
]


def main():
    for name in ("models/credit_default_model.onnx", "models/best_scaler.joblib"):
        if not (ROOT / name).is_file():
            raise SystemExit(f"Missing {name}; restore the ONNX model and scaler first")
    environment = dict(os.environ, GRAFANA_ADMIN_PASSWORD="isolated-smoke-test")
    subprocess.run([*COMPOSE, "up", "-d", "--build"], env=environment, check=True)
    print(f"Grafana: {URL}\nLogin: admin / isolated-smoke-test", flush=True)
    print("Traffic continues in Docker. Stop: make monitoring-demo-down", flush=True)
    wait_for(
        lambda: get("http://localhost:3000/api/health")["database"] == "ok",
        "Grafana ready",
    )
    wait_for(
        lambda: get(
            "http://localhost:3000/api/dashboards/uid/scoring-local",
            auth="admin:isolated-smoke-test",
        )["dashboard"]["panels"],
        "live dashboard provisioned",
    )
    if os.environ.get("DEMO_OPEN_BROWSER", "1") == "1":
        webbrowser.open(URL)
    dashboard = json.loads(
        (ROOT / "monitoring/demo/dashboards/scoring-local.json").read_text()
    )
    for panel in dashboard["panels"]:
        for target in panel["targets"]:
            source = panel["datasource"]["uid"]
            if source == "prometheus":
                url = "http://localhost:9090/api/v1/query?" + urlencode(
                    {"query": target["expr"]}
                )
            else:
                url = "http://localhost:3100/loki/api/v1/query_range?" + urlencode(
                    {"query": target["expr"], "since": "5m", "limit": 10}
                )
            wait_for(
                lambda: get(url)["data"]["result"], f"panel has data: {panel['title']}"
            )
    print("PASS: all local dashboard queries return data; refresh 5s", flush=True)


if __name__ == "__main__":
    main()
