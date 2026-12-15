"""Create N ordinary test stores for the load test (scripts/seed_merchant.py, with the demo products of two categories)
and write keys.txt for tools/loadtest/shoppers.py. TEST databases only.

    python tools/loadtest/seed_stores.py --stores 20 --domain localhost:3000 --out keys.txt
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CATS = [("sunglasses", "SUN-001,SUN-002"), ("headwear", "CAP-001,HAT-001"), ("earrings", "EAR-001,EAR-002")]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--stores", type=int, default=20)
    ap.add_argument("--domain", default="localhost:3000")
    ap.add_argument("--out", default="keys.txt")
    a = ap.parse_args()
    lines = []
    for i in range(1, a.stores + 1):
        cat, products = CATS[i % len(CATS)]
        out = subprocess.run([sys.executable, str(ROOT / "scripts/seed_merchant.py"), "--name", f"Load test shop {i:02d}",
                              "--email", f"loadtest{i:02d}@loadtest.invalid", "--password", "load-test-password-1",
                              "--domain", a.domain, "--demo-products", cat], capture_output=True, text=True)
        m = re.search(r"(pk_[A-Za-z0-9_\-]+)", out.stdout)
        if not m:
            print(out.stdout, out.stderr)
            return 1
        lines.append(f"{m.group(1)} {products}")
        print(f"store {i:02d}: {cat}")
    Path(a.out).write_text("\n".join(lines) + "\n")
    print(f"wrote {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
