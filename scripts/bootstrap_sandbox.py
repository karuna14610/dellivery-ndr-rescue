"""Create a sandbox tenant, seed a few NDRs and print the real response shapes.

Run this FIRST. If a field name differs from what app/agent.py expects (awb, reason_code, language,
customer_name, city), the printed JSON tells you exactly what to change.

    python scripts/bootstrap_sandbox.py [--base https://d2fx6o52qv8n2b.cloudfront.net]
"""
import argparse
import json
import time

import httpx

ap = argparse.ArgumentParser()
ap.add_argument("--base", default="https://d2fx6o52qv8n2b.cloudfront.net")
ap.add_argument("--name", default="karuna-ndr-rescue")
a = ap.parse_args()


def call(method, path, key=None, **kw):
    for _ in range(5):
        r = httpx.request(method, a.base + path, headers={"Authorization": f"Bearer {key}"} if key else {}, timeout=15, **kw)
        if r.status_code == 429:
            time.sleep(float(r.headers.get("Retry-After", "2")))
            continue
        if r.status_code >= 500:
            time.sleep(1)
            continue
        return r
    return r


r = call("POST", "/v1/sandbox/tenants", json={"name": a.name})
print("TENANT:", r.status_code, r.text[:300])
tenant = r.json()
key = tenant.get("api_key") or tenant.get("key") or tenant.get("token")
print("\n>>> put this in .env as TMS_API_KEY=", key, "\n")
for reason, lang in (("customer_unreachable", "hinglish"), ("wrong_address", "ta"), ("not_ordered", "en"), ("refused", "hi")):
    r = call("POST", "/v1/sandbox/ndr", key, json={"reason_code": reason, "language": lang, "customer_name": "Test Customer"})
    print("NEW NDR:", reason, r.status_code, r.text[:300])
r = call("GET", "/v1/ndr?status=open&page=1&per_page=5", key)
print("\nNDR LIST shape:", json.dumps(r.json(), indent=2, ensure_ascii=False)[:1500])
items = r.json().get("items") or r.json().get("data") or []
if items:
    awb = items[0].get("awb")
    print("\nSHIPMENT shape:", json.dumps(call("GET", f"/v1/shipments/{awb}", key).json(), indent=2)[:1200])
for pin in ("600042", "560001", "999999", "000000"):
    r = call("GET", f"/v1/pincodes/{pin}", key)
    print("PINCODE", pin, r.status_code, r.text[:200])
