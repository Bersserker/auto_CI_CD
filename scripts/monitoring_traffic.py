"""Continuous synthetic traffic for the local ONNX observability demo."""

import argparse
import json
from pathlib import Path
import random
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen


def payload(rng):
    values = dict(
        limit_bal=rng.choice([50000, 100000, 200000, 500000]),
        sex=rng.choice([1, 2]),
        education=rng.randint(1, 3),
        marriage=rng.randint(1, 2),
        age=rng.randint(21, 70),
    )
    for name in ("pay_0", "pay_2", "pay_3", "pay_4", "pay_5", "pay_6"):
        values[name] = rng.randint(-1, 3)
    for index in range(1, 7):
        values[f"bill_amt{index}"] = rng.randint(0, 100000)
        values[f"pay_amt{index}"] = rng.randint(0, 20000)
    return values


def generate(url, rps, requests, failure_file=Path("/incidents/fail")):
    rng = random.Random(42)
    counts = {"success": 0, "expected_503": 0, "unexpected": 0}
    started = time.monotonic()
    sent = 0
    failure_file.unlink(missing_ok=True)
    try:
        while requests == 0 or sent < requests:
            # A 15-second incident every 90 seconds; first incident starts at 15s.
            elapsed = time.monotonic() - started
            incident = 15 <= elapsed % 90 < 30
            if incident:
                failure_file.touch()
            else:
                failure_file.unlink(missing_ok=True)
            request = Request(
                url + "/predict",
                data=json.dumps(payload(rng)).encode(),
                headers={"Content-Type": "application/json"},
            )
            try:
                with urlopen(request, timeout=5) as response:
                    result = json.load(response)
                    if result.get("prediction") not in (0, 1):
                        raise ValueError("Invalid prediction response")
                counts["success"] += 1
            except HTTPError as error:
                key = "expected_503" if incident and error.code == 503 else "unexpected"
                counts[key] += 1
            except (OSError, ValueError):
                counts["unexpected"] += 1
            sent += 1
            if sent % max(1, int(rps * 5)) == 0 or sent == requests:
                print(
                    json.dumps(dict(sent=sent, incident=incident, **counts)), flush=True
                )
            # Vary load every 10s, without trying to catch up after slow requests.
            multiplier = 1 if int(elapsed / 10) % 2 == 0 else 0.5
            time.sleep(1 / (rps * multiplier))
    finally:
        failure_file.unlink(missing_ok=True)
    return counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://app:8000")
    parser.add_argument("--rps", type=float, default=5)
    parser.add_argument("--requests", type=int, default=0, help="0 means continuous")
    args = parser.parse_args()
    if not 0 < args.rps <= 100 or args.requests < 0:
        parser.error("rps must be in (0, 100], requests must be nonnegative")
    counts = generate(args.url, args.rps, args.requests)
    if counts["unexpected"]:
        raise SystemExit(f"Unexpected failures: {counts}")


if __name__ == "__main__":
    main()
