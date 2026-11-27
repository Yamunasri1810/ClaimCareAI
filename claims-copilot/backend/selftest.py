import json
from pathlib import Path
from engine import analyze
ok = 0
for p in sorted((Path(__file__).parent / "data" / "claims").glob("*.json")):
    c = json.loads(p.read_text())
    f = analyze(c)
    good = f["decision"] == c["expected"]
    ok += good
    print(f"{'OK ' if good else 'BAD'} {c['id']} {c['scenario']:<42} -> {f['decision']:<17} conf={f['confidence']:.0%} payable={f['financials']['estimated_payable']}")
print(f"{ok}/12 match expected")
