def build_graph(prompt: str):
    return {
        "nodes": [
            {"module":"planning"},
            {"module":"database"},
            {"module":"backend"},
            {"module":"frontend"},
            {"module":"qa"},
            {"module":"release"}
        ]
    }
