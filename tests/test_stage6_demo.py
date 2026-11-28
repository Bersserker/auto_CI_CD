"""Live exporter preserves metric labels and does not expose input data."""

from io import BytesIO

from prometheus_client.parser import text_string_to_metric_families

from src.monitoring import drift_exporter as exporter


def request(path):
    handler = exporter.Handler.__new__(exporter.Handler)
    handler.path = path
    handler.wfile = BytesIO()
    codes = []
    handler.send_response = codes.append
    handler.send_error = codes.append
    handler.send_header = lambda *args: None
    handler.end_headers = lambda: None
    handler.do_GET()
    return codes, handler.wfile.getvalue().decode()


def test_live_metrics_and_report_allowlist(tmp_path, monkeypatch):
    monkeypatch.setattr(exporter, "ROOT", tmp_path)
    live = tmp_path / "live"
    live.mkdir()
    (live / "metrics.prom").write_text(
        'scoring_data_drift_detected 1\nscoring_feature_psi{feature="age"} 0.3\n'
    )
    (live / "evidently.html").write_text("<html>simulated report</html>")
    (tmp_path / "reference.csv").write_text("private input")
    codes, body = request("/metrics")
    assert codes == [200]
    samples = [
        sample
        for family in text_string_to_metric_families(body)
        for sample in family.samples
    ]
    assert samples[1].labels == {"scenario": "live", "feature": "age"}
    assert samples[1].value == 0.3
    assert request("/live/evidently.html")[0] == [200]
    for path in ("/reference.csv", "/live/summary.json", "/../reference.csv"):
        assert request(path)[0] == [404]
