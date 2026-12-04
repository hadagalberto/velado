import os
from time import perf_counter

from velado import detect


def test_detection_throughput() -> None:
    # Each record contains exactly one formatted CPF (ENEM 2009 question 158)
    # and a reserved-domain address (RFC 2606). Delimiters separate the spans.
    record = "Registro de suporte. CPF: 123.456.789-09; resposta: sample@example.com.\n"
    enabled = bool(os.environ.get("VELADO_BENCHMARK"))
    previous: float | None = None
    detect(record)  # Warm the packaged resources outside the measurement.
    for count in (64, 128, 256):
        text = record * count
        start = perf_counter() if enabled else 0.0
        findings = detect(text)
        if enabled:
            seconds = perf_counter() - start
            print(f"{len(text):5} bytes | {len(text) / 1024 / seconds:7.1f} KiB/s")
            if previous is not None:
                # Doubling input permits 3x runtime, with slack for scheduler jitter.
                assert seconds < 3 * previous + 0.05
            previous = seconds
        assert len(findings) == 2 * count
