import requests
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

BASE_URL = "http://127.0.0.1:5000"
BOOK_ID = 4


def purchase(barrier, number):
    barrier.wait()

    try:
        response = requests.post(
            f"{BASE_URL}/purchase/{BOOK_ID}",
            timeout=15
        )

        return number, response.status_code, response.json()

    except (requests.RequestException, ValueError) as error:
        return number, "ERROR", str(error)


def main():
    # Read stock before test
    response = requests.get(
        f"{BASE_URL}/info/{BOOK_ID}",
        timeout=10
    )
    response.raise_for_status()

    book = response.json()

    print("Initial stock:", book["quantity"])

    # Safety check: do not purchase unless exactly one copy remains
    if book["quantity"] != 1:
        print("TEST NOT RUN: Stock must be exactly 1.")
        return

    barrier = Barrier(2)

    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = [
            executor.submit(purchase, barrier, 1),
            executor.submit(purchase, barrier, 2)
        ]

        results = [future.result() for future in futures]

    for number, status, result in results:
        print(f"Request {number}: HTTP {status}")
        print(result)

    # Read final stock
    response = requests.get(
        f"{BASE_URL}/info/{BOOK_ID}",
        timeout=10
    )
    response.raise_for_status()

    final_stock = response.json()["quantity"]

    success_count = sum(
        1 for _, status, _ in results if status == 200
    )

    conflict_count = sum(
        1 for _, status, _ in results if status == 409
    )

    print("Final stock:", final_stock)
    print("Successful purchases:", success_count)
    print("Rejected purchases:", conflict_count)

    if (
        success_count == 1
        and conflict_count == 1
        and final_stock == 0
    ):
        print("CONCURRENCY TEST PASSED")
    else:
        print("CONCURRENCY TEST FAILED OR INCONCLUSIVE")


if __name__ == "__main__":
    main()
