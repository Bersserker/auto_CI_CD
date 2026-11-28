"""Recompute Evidently windows against a fixed reference; all data is simulated."""

import json
import os
from pathlib import Path
import tempfile
import time

import pandas as pd

from src.api.onnx_model import ONNXModel
from src.config import BEST_NN_ONNX_PATH, BEST_NN_SCALER_PATH
from src.features.build_features import build_features
from src.monitoring.model_drift import FEATURES, evaluate

ROOT = Path("artifacts/stage6/drift")
PHASES = ("baseline", "data-drift", "concept-drift", "baseline")


def publish(reference, batch, phase, cycle, model):
    batch = batch.copy()
    batch["probability"] = model.probability(build_features(batch[FEATURES]))
    if phase == "concept-drift":
        batch["target"] = 1 - (batch.probability >= 0.5).astype(int)
    destination = ROOT / "live"
    destination.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ROOT) as directory:
        directory = Path(directory)
        result = evaluate(reference, batch, directory, simulated=True)
        with (directory / "metrics.prom").open("a") as stream:
            stream.write(f"scoring_demo_phase {PHASES.index(phase)}\n")
            stream.write(f"scoring_demo_window_total {cycle + 1}\n")
            stream.write(f"scoring_demo_window_timestamp_seconds {time.time()}\n")
            for feature, value in result["feature_psi"].items():
                stream.write(f'scoring_feature_psi{{feature="{feature}"}} {value}\n')
        for name in (
            "evidently.html",
            "evidently.json",
            "summary.json",
            "metrics.prom",
        ):
            os.replace(directory / name, destination / name)
    print(
        json.dumps(
            dict(
                window=cycle + 1,
                phase=phase,
                data_drift=result["data_drift"],
                concept_drift=result["concept_drift_suspected"],
            )
        ),
        flush=True,
    )


def main():
    interval = float(os.environ.get("STAGE6_WINDOW_SECONDS", "45"))
    if interval < 20:
        raise SystemExit("STAGE6_WINDOW_SECONDS must be >=20")
    reference = pd.read_csv(ROOT / "reference.csv")
    batches = {phase: pd.read_csv(ROOT / f"{phase}.csv") for phase in set(PHASES)}
    model = ONNXModel(BEST_NN_ONNX_PATH, BEST_NN_SCALER_PATH)
    cycle = 0
    while True:
        start = time.monotonic()
        phase = PHASES[cycle % len(PHASES)]
        batch = batches[phase].sample(n=1000, replace=True, random_state=100 + cycle)
        publish(reference, batch, phase, cycle, model)
        cycle += 1
        time.sleep(max(0, interval - (time.monotonic() - start)))


if __name__ == "__main__":
    main()
