#!/usr/bin/env python3
"""APInex smoke test for AUTOMATION.

Standalone on purpose: this does NOT touch the production pipeline,
does NOT publish anything, and never prints the API key.

Reads the key only from the APINEX_API_KEY environment variable
(GitHub Actions secret). Optional: APINEX_TEST_MODELS="model1,model2"
"""

from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.request

BASE_URL = "https://api.apinex.bond/v1"
DEFAULT_CANDIDATES = [
    "free/deepseek-v4.1-flash",
    "free/gemini-3.1-pro",
    "free/kimi-k3",
    "free/glm-5.3-flash",
]


def call(method: str, path: str, key: str, body: dict | None = None) -> tuple[int, dict, float]:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        BASE_URL + path,
        data=data,
        method=method,
        headers={
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
        },
    )
    start = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            payload = json.loads(resp.read().decode("utf-8", "replace") or "{}")
            return resp.status, payload, time.perf_counter() - start
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", "replace")[:300]
        return exc.code, {"error_body": raw}, time.perf_counter() - start
    except Exception as exc:  # network, timeout, bad JSON, etc.
        return 0, {"error": f"{type(exc).__name__}: {exc}"[:300]}, time.perf_counter() - start


def main() -> int:
    key = os.getenv("APINEX_API_KEY", "").strip()
    if not key or "your_" in key:
        print("APINEX_API_KEY secret missing hai. Pehle GitHub Secret me dalo.")
        return 2

    # 1) Live model list — model names badal sakte hain, isliye pehle check.
    status, payload, secs = call("GET", "/models", key)
    print(f"[models] HTTP {status} in {secs:.1f}s")
    if status != 200:
        print(f"[models] fail: {str(payload)[:300]}")
        return 1
    live_ids = [str(m.get("id", "")) for m in payload.get("data", []) if isinstance(m, dict)]
    print(f"[models] total {len(live_ids)} models mile")

    wanted = [m.strip() for m in os.getenv("APINEX_TEST_MODELS", "").split(",") if m.strip()]
    candidates = wanted or DEFAULT_CANDIDATES
    to_test = [m for m in candidates if m in live_ids]
    skipped = [m for m in candidates if m not in live_ids]
    if skipped:
        print(f"[models] live list me nahi mile, skip: {skipped}")
    if not to_test:
        print("[models] koi candidate model live list me nahi hai. APINEX_TEST_MODELS set karke dobara chalao.")
        print("[models] kuch live free models:", [m for m in live_ids if m.startswith("free/")][:15])
        return 1

    # 2) Har candidate par ek chhota JSON test.
    passed = 0
    for model in to_test:
        status, payload, secs = call(
            "POST",
            "/chat/completions",
            key,
            {
                "model": model,
                "temperature": 0.2,
                "max_tokens": 120,
                "messages": [
                    {"role": "system", "content": "Reply with a single valid JSON object only."},
                    {
                        "role": "user",
                        "content": 'Ek Hinglish hook banao aur JSON do: {"ok": true, "hook": "3-8 words ka hook"}',
                    },
                ],
            },
        )
        ok_json = False
        hook = ""
        try:
            content = payload["choices"][0]["message"]["content"]
            parsed = json.loads(content[content.index("{") : content.rindex("}") + 1])
            ok_json = isinstance(parsed, dict)
            hook = str(parsed.get("hook", ""))[:60]
        except Exception:
            pass
        usage = payload.get("usage") if isinstance(payload, dict) else None
        result = "PASS" if status == 200 and ok_json else "FAIL"
        if result == "PASS":
            passed += 1
        print(f"[{result}] {model} HTTP {status} {secs:.1f}s json={ok_json} usage={usage} hook={hook!r}")
        if result == "FAIL":
            print(f"       detail: {str(payload)[:300]}")

    print(f"\nResult: {passed}/{len(to_test)} models pass")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
