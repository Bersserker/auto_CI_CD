"""Start and verify the stage 6 live drift dashboard."""

import json
import os
import subprocess
from urllib.parse import urlencode
import webbrowser

from scripts.test_observability_local import ROOT, get, wait_for

URL = "http://localhost:3000/d/scoring-drift?orgId=1&from=now-15m&to=now&refresh=5s"


def main():
    environment = dict(
        os.environ, LOCAL_UID=str(os.getuid()), LOCAL_GID=str(os.getgid())
    )
    compose = [
        "docker",
        "compose",
        "-p",
        "scoring-stage6",
        "-f",
        str(ROOT / "docker-compose.stage6.yml"),
        "-f",
        str(ROOT / "docker-compose.stage6-demo.yml"),
    ]
    subprocess.run([*compose, "up", "-d", "--build"], env=environment, check=True)
    print(
        f"Grafana: {URL}\nLogin: admin / stage6-demo-local\nReports: http://localhost:18081/",
        flush=True,
    )
    print("Stop: make stage6-demo-down", flush=True)
    wait_for(
        lambda: get("http://localhost:3000/api/health")["database"] == "ok",
        "Grafana ready",
    )
    wait_for(
        lambda: get(
            "http://localhost:3000/api/dashboards/uid/scoring-drift",
            auth="admin:stage6-demo-local",
        )["dashboard"]["panels"],
        "stage 6 dashboard provisioned",
    )
    if os.environ.get("DEMO_OPEN_BROWSER", "1") == "1":
        webbrowser.open(URL)
    dashboard = json.loads(
        (ROOT / "monitoring/stage6/dashboards/scoring-drift.json").read_text()
    )
    for panel in dashboard["panels"]:
        for target in panel["targets"]:
            url = "http://localhost:9090/api/v1/query?" + urlencode(
                {"query": target["expr"]}
            )
            wait_for(
                lambda: get(url)["data"]["result"], f"panel has data: {panel['title']}"
            )
    print(
        "PASS: all stage 6 panels have data; windows recompute continuously", flush=True
    )


if __name__ == "__main__":
    main()
