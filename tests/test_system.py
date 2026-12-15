"""
Runs the 14 required Lab 2 tests against a real Docker deployment.

    python3 tests/test_system.py

It starts a SEPARATE copy of the system (project "bazar-test", port 5050)
with empty databases, and deletes only that copy at the end. Your normal
"bazar-lab2" containers and data are not used.

Results are printed and also saved to docs/test-results.txt.
Only the Python standard library is needed.
"""
import json
import os
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RESULTS = ROOT / "docs" / "test-results.txt"
PROJECT = "bazar-test"
PORT = "5050"
URL = f"http://127.0.0.1:{PORT}"

lines = []


# ---------------------------------------------------------------- helpers

def say(text=""):
    print(text, flush=True)
    lines.append(text)


def check(condition, text):
    """Print one piece of evidence, and stop the test if it is false."""
    say(f"   {'ok ' if condition else 'BAD'} {text}")
    assert condition, text


def compose(*args):
    """Run docker compose on the test project only."""
    result = subprocess.run(
        ["docker", "compose", "-p", PROJECT, *args],
        cwd=ROOT, capture_output=True, text=True,
        env={**os.environ, "FRONTEND_PORT": PORT}
    )
    if result.returncode != 0:
        raise RuntimeError(f"docker compose {args}: {result.stderr[-1500:]}")
    return result.stdout


def call(method, path, body=None, key=None):
    """Send a request to the frontend. Returns (status, data, served by)."""
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Idempotency-Key"] = key

    request = urllib.request.Request(
        URL + path, method=method, headers=headers,
        data=json.dumps(body).encode() if body is not None else None
    )
    try:
        response = urllib.request.urlopen(request, timeout=40)
    except urllib.error.HTTPError as error:
        response = error

    with response:
        server = response.headers.get("X-Served-By", "")
        return response.status, json.load(response), server.split(":")[0]


def info(book):
    return call("GET", f"/info/{book}")


def buy(book, key=None):
    return call("POST", f"/purchase/{book}", key=key)


def change(book, **fields):
    return call("PUT", f"/update/{book}", body=fields)


def stats():
    return call("GET", "/cache/stats")[1]


def databases():
    """Read each replica's own database directly, not through the balancer."""
    code = (
        "import json, requests\n"
        "g = lambda u: requests.get(u, timeout=10).json()\n"
        "print(json.dumps({"
        "'catalog-1': g('http://catalog-1:5001/replicate'),"
        "'catalog-2': g('http://catalog-2:5001/replicate'),"
        "'order-1': g('http://order-1:5002/orders'),"
        "'order-2': g('http://order-2:5002/orders')}))"
    )
    data = json.loads(compose("exec", "-T", "frontend", "python", "-c", code))
    return {
        name: {row["id"]: row for row in rows} for name, rows in data.items()
    }


def set_stock(book, wanted):
    current = databases()["catalog-1"][book]["quantity"]
    status, data, _ = change(book, quantity_change=wanted - current)
    assert status == 200 and data["quantity"] == wanted, data


def in_sync(data):
    return (
        data["catalog-1"] == data["catalog-2"]
        and data["order-1"].keys() == data["order-2"].keys()
    )


def wait_until(condition, seconds=40):
    end = time.time() + seconds
    while time.time() < end:
        try:
            if condition():
                return True
        except (RuntimeError, OSError):
            pass    # a container is still starting, so try again
        time.sleep(1)
    return False


def all_up():
    data = call("GET", "/replicas")[1]
    return all(r["up"] for group in data.values() for r in group.values())


def show_logs(service, *words, last=1):
    """Show the newest log lines of a service that contain one of the words."""
    log = compose("logs", "--no-log-prefix", service).splitlines()
    found = [line for line in log if any(word in line for word in words)]
    for line in found[-last:]:
        say(f"   log {service}: {line}")
    return found


# ------------------------------------------------------------------ tests

def test_01_normal_query():
    """Normal catalog query"""
    status, books, _ = call("GET", "/search/distributed%20systems")
    check(status == 200 and [b["id"] for b in books] == [1, 2, 5],
          "search returns books 1, 2 and 5")

    status, book, _ = info(7)
    check(status == 200 and book["title"] == "Spring in the Pioneer Valley",
          f"info/7 returns '{book['title']}'")

    check(info(99)[0] == 404, "an unknown book returns 404")


def test_02_cache_miss():
    """Cache miss"""
    before = stats()
    server = info(1)[2]
    check(server.startswith("catalog"), f"first request answered by {server}")
    check(stats()["misses"] == before["misses"] + 1, "misses went up by 1")


def test_03_cache_hit():
    """Cache hit"""
    before = stats()
    server = info(1)[2]
    check(server == "cache", f"same request again answered by {server}")
    check(stats()["hits"] == before["hits"] + 1, "hits went up by 1")
    show_logs("frontend", "Cache HIT")


def test_04_round_robin():
    """Round Robin distribution"""
    catalog = [call("GET", "/search/x")[2] for _ in range(6)]
    check(Counter(catalog) == {"catalog-1": 3, "catalog-2": 3}
          and all(a != b for a, b in zip(catalog, catalog[1:])),
          f"catalog turns: {', '.join(catalog)}")

    # Book 99 does not exist, so this uses the order servers but buys nothing
    order = [buy(99)[2] for _ in range(6)]
    check(Counter(order) == {"order-1": 3, "order-2": 3}
          and all(a != b for a, b in zip(order, order[1:])),
          f"order turns: {', '.join(order)}")


def test_05_catalog_replication():
    """Catalog replication"""
    old = databases()["catalog-1"][2]
    change(2, price=55, quantity_change=4)
    data = databases()

    for name in ("catalog-1", "catalog-2"):
        new = data[name][2]
        check(new["price"] == 55 and new["quantity"] == old["quantity"] + 4
              and new["version"] == old["version"] + 1,
              f"{name} database: price {new['price']}, "
              f"quantity {new['quantity']}, version {new['version']}")

    show_logs("catalog-1", "Replicated")
    show_logs("catalog-2", "Replica write")


def test_06_order_replication():
    """Order replication"""
    for key in ("replicated-1", "replicated-2"):
        server = buy(3, key)[2]
        data = databases()
        check(key in data["order-1"] and key in data["order-2"],
              f"order {key}, taken by {server}, is in both databases")


def test_07_successful_purchase():
    """Successful purchase, and the same purchase repeated"""
    before = databases()["catalog-1"][6]["quantity"]
    status, data, _ = buy(6, "once")
    check(status == 200, f"{status}: {data.get('message')}")

    status, data, _ = buy(6, "once")
    check(status == 200 and data.get("already_completed"),
          "same key again: already completed")

    data = databases()
    check(data["catalog-1"][6]["quantity"] == before - 1,
          f"stock went from {before} to {before - 1}, only once")
    check(sum(o["book_id"] == 6 for o in data["order-1"].values()) == 1,
          "exactly 1 order was saved")


def test_08_out_of_stock():
    """Purchase when stock is zero"""
    set_stock(6, 0)
    before = len(databases()["order-1"])
    status, data, _ = buy(6)
    after = databases()
    check(status == 409, f"{status}: {data.get('error')}")
    check(after["catalog-1"][6]["quantity"] == 0, "stock is still 0")
    check(len(after["order-1"]) == before, "no order was saved")


def cache_is_invalidated_by(write, book):
    """Cache a book, change it, then check that the next read is fresh."""
    info(book)
    check(info(book)[2] == "cache", "before: the book is in the cache")

    before = stats()["invalidations"]
    write()
    check(stats()["invalidations"] > before, "the cache was invalidated")

    _, data, server = info(book)
    check(server.startswith("catalog"), f"after: cache miss, read {server}")
    check(info(book)[2] == "cache", "then the fresh value is cached again")

    log = show_logs("catalog-1", "Invalidation confirmed", "book updated",
                    last=2)
    check("confirmed" in log[-2] and "updated" in log[-1],
          "invalidation was confirmed BEFORE the write")
    return data


def test_09_invalidation_after_purchase():
    """Cache invalidation after purchase"""
    old = databases()["catalog-1"][1]["quantity"]
    new = cache_is_invalidated_by(lambda: buy(1), 1)["quantity"]
    check(new == old - 1, f"fresh stock {new} (was {old})")


def test_10_invalidation_after_update():
    """Cache invalidation after stock and price update"""
    old = databases()["catalog-1"][1]["quantity"]
    data = cache_is_invalidated_by(
        lambda: change(1, price=65, quantity_change=5), 1
    )
    check(data["quantity"] == old + 5 and data["price"] == 65,
          f"fresh stock {data['quantity']} (was {old}), price 65")


def test_11_same_data():
    """Both replicas return the same data"""
    data = databases()
    check(data["catalog-1"] == data["catalog-2"],
          f"all {len(data['catalog-1'])} books are identical, "
          "including versions")
    check(data["order-1"].keys() == data["order-2"].keys(),
          f"all {len(data['order-1'])} orders are on both order replicas")


def test_12_concurrent_purchases():
    """Concurrent purchases: 30 customers, 10 copies"""
    set_stock(4, 10)
    orders_before = len(databases()["order-1"])

    lowest = [10]       # lowest stock confirmed to any customer so far
    lock = threading.Lock()
    finished = threading.Event()
    reads, stale = [], []

    def customer(_):
        status, data, _ = buy(4)
        if status == 200:
            with lock:
                lowest[0] = min(lowest[0], data["remaining_quantity"])
        return status

    def reader():
        while not finished.is_set():
            limit = lowest[0]
            status, data, _ = info(4)
            if status == 200:
                reads.append(1)
                if data["quantity"] > limit:
                    stale.append((limit, data["quantity"]))

    readers = [threading.Thread(target=reader) for _ in range(4)]
    for thread in readers:
        thread.start()

    with ThreadPoolExecutor(30) as pool:
        results = Counter(pool.map(customer, range(30)))

    finished.set()
    for thread in readers:
        thread.join()

    check(results[200] == 10, f"answers: {dict(results)}")
    check(wait_until(lambda: in_sync(databases())), "replicas are identical")

    data = databases()
    check(data["catalog-1"][4]["quantity"] == 0, "final stock is 0")
    check(len(data["order-1"]) == orders_before + 10, "exactly 10 new orders")
    check(reads and not stale, f"{len(reads)} reads at the same time, "
                               "none older than a confirmed purchase")


def test_13_failover():
    """Replica failure and failover"""
    set_stock(5, 20)
    orders_before = len(databases()["order-1"])

    say("   -- order-1 is killed during 10 purchases")
    servers, answers = [], []
    for number in range(10):
        if number == 4:
            compose("kill", "order-1")
        status, _, server = buy(5)
        answers.append(status)
        servers.append(server)

    check(answers == [200] * 10, f"all 10 succeeded: {', '.join(servers)}")

    compose("start", "order-1")
    check(wait_until(lambda: all_up() and in_sync(databases())),
          "order-1 came back and caught up")

    data = databases()
    check(data["catalog-1"][5]["quantity"] == 10
          and len(data["order-1"]) == orders_before + 10,
          "stock fell by exactly 10, with exactly 10 orders")

    say("   -- catalog-2 (backup) is stopped")
    compose("stop", "catalog-2")
    check([call("GET", "/search/x")[0] for _ in range(4)] == [200] * 4,
          "reads still work")
    check(change(5, quantity_change=1)[0] == 200, "writes still work")
    compose("start", "catalog-2")
    check(wait_until(lambda: all_up() and in_sync(databases())),
          "catalog-2 came back and caught up")

    say("   -- catalog-1 (primary) is stopped")
    compose("stop", "catalog-1")
    check(call("GET", "/search/x")[0] == 200, "reads still work")
    status, data, _ = buy(5)
    check(status == 503, f"purchases are refused: {data.get('error')}")
    compose("start", "catalog-1")
    check(wait_until(lambda: all_up() and buy(5)[0] == 200),
          "purchases work again after it returns")
    show_logs("frontend", "FAILOVER")


def test_14_persistence():
    """Data persistence after recreating all containers"""
    check(wait_until(lambda: in_sync(databases())), "replicas are identical")
    before = databases()
    compose("down")     # removes the containers but keeps the volumes
    check(not compose("ps", "-aq").strip(), "all containers were removed")
    compose("up", "-d", "--wait")
    check(databases() == before,
          f"all 4 databases are unchanged ({len(before['catalog-1'])} books, "
          f"{len(before['order-1'])} orders)")


# ----------------------------------------------------------------- runner

def main():
    tests = [function for name, function in sorted(globals().items())
             if name.startswith("test_")]
    passed = 0

    say("BAZAR.COM LAB 2 - SYSTEM TEST RESULTS")
    say(datetime.now().strftime("Run on %Y-%m-%d at %H:%M:%S"))

    # Start from empty databases, even if an earlier run was interrupted
    compose("down", "-v")

    try:
        print("Building and starting the test system...", flush=True)
        compose("up", "-d", "--build", "--wait")

        for number, test in enumerate(tests, 1):
            say(f"\nTest {number}: {test.__doc__}")
            try:
                test()
                passed += 1
                say("   PASSED")
            except Exception as error:
                say(f"   FAILED: {type(error).__name__}: {error}")

        say(f"\nRESULT: {passed} of {len(tests)} tests passed")

    finally:
        # Deletes only the "bazar-test" containers, volumes and images
        compose("down", "-v", "--rmi", "local")
        RESULTS.write_text("\n".join(lines) + "\n")
        print(f"Saved to {RESULTS.relative_to(ROOT)}")

    sys.exit(0 if passed == len(tests) else 1)


if __name__ == "__main__":
    main()
