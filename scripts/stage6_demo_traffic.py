"""Continuous synthetic A/B and shadow requests through real Seldon models."""

import json
import random
import time
from urllib.request import Request, urlopen
import uuid

from scripts.monitoring_traffic import payload


def main():
    rng = random.Random(42)
    sent = errors = 0
    while True:
        mode = "ab" if sent % 2 else "shadow"
        request = Request(
            f"http://gateway:8000/predict?mode={mode}",
            data=json.dumps(payload(rng)).encode(),
            headers={
                "Content-Type": "application/json",
                "X-Request-ID": uuid.uuid4().hex,
            },
        )
        try:
            with urlopen(request, timeout=15) as response:
                result = json.load(response)
                if result.get("prediction") not in (0, 1):
                    raise ValueError("Invalid prediction")
        except (OSError, ValueError):
            errors += 1
        sent += 1
        if sent % 20 == 0:
            print(json.dumps(dict(sent=sent, errors=errors)), flush=True)
        time.sleep(0.5)


if __name__ == "__main__":
    main()
