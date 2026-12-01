"""One-off diagnostic: run the health check for every registered workflow against one
system, using the app's own stored, encrypted RFC credentials. Prints each requirement's
status so bugs show up without using the UI one workflow at a time.

Usage (from sage_api):
    uv run python scripts/test_workflows.py <system_label>
"""
import asyncio
import sys

from sage.services import build_services


async def main():
    if len(sys.argv) != 2:
        print(f"usage: {sys.argv[0]} <system_label>")
        sys.exit(1)
    label = sys.argv[1]

    svc = await build_services(data_dir=".data", key_dir=".keys")
    system = await svc.systems.by_label(label)
    if not system:
        print(f"no system registered with label {label!r}")
        sys.exit(1)

    for name in svc.workflows:
        print(f"\n== {name} ==")
        try:
            results = await svc.health.check(system["id"], name, "test_workflows.py")
            for r in results:
                print(f"  {r['status']:8} {r['req_kind']}:{r['req_key']}: {r['message']}")
        except Exception as e:
            print(f"  ERROR: {type(e).__name__}: {e}")
    svc.rfc.drop(system["id"])


if __name__ == "__main__":
    asyncio.run(main())
