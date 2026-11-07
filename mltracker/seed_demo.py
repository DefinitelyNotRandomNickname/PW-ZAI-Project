import argparse
import os
import random
import sys
from datetime import datetime, timedelta, timezone

import requests


DEMO_SERIES = [
    ("ResNet18 / CIFAR-10", "#356ae6", "circle", 71, 93),
    ("MobileNetV3 / CIFAR-10", "#d45113", "triangle", 68, 90),
    ("ViT Tiny / CIFAR-10", "#16856b", "rectRounded", 61, 91),
]


class ApiClient:
    def __init__(self, base_url):
        self.base_url = base_url.rstrip("/")
        self.session = requests.Session()
        self.session.headers["Accept"] = "application/json"

    def request(self, method, path, **kwargs):
        response = self.session.request(method, self.base_url + path, timeout=15, **kwargs)
        if response.status_code >= 400:
            try:
                problem = response.json()
                message = problem.get("detail") or problem.get("title")
            except ValueError:
                message = response.text or response.reason
            raise RuntimeError(f"{method} {path}: {response.status_code} {message}")
        return response


def build_values(start, end, count, seed):
    random.seed(seed)
    if count == 1:
        return [float(end)]
    values = []
    for index in range(count):
        progress = index / (count - 1)
        curve = 1 - (1 - progress) ** 2.2
        value = start + (end - start) * curve + random.uniform(-0.8, 0.8)
        values.append(round(min(100, max(0, value)), 2))
    return values


def seed(api_url, username, password, count):
    client = ApiClient(api_url)
    login = client.request(
        "POST", "/api/auth/login", json={"username": username, "password": password}
    ).json()
    client.session.headers["Authorization"] = f"Bearer {login['accessToken']}"
    existing = {item["name"]: item for item in client.request("GET", "/api/series").json()}
    first_timestamp = datetime.now(timezone.utc).replace(microsecond=0) - timedelta(hours=count)

    for series_index, (name, color, icon, start, end) in enumerate(DEMO_SERIES):
        series = existing.get(name)
        if not series:
            series = client.request(
                "POST",
                "/api/series",
                json={
                    "name": name,
                    "minValue": 0,
                    "maxValue": 100,
                    "color": color,
                    "icon": icon,
                    "unit": "%",
                },
            ).json()
        measurements = client.request(
            "GET", f"/api/measurements?series={series['id']}&limit=10000"
        ).json()
        missing = max(0, count - len(measurements))
        if not missing:
            print(f"{name}: already has {len(measurements)} measurements")
            continue

        sensor = client.request(
            "POST",
            "/api/sensors",
            json={"name": f"Demo loader — {name}", "seriesId": series["id"]},
        ).json()
        values = build_values(start, end, missing, 100 + series_index)
        headers = {"X-API-Key": sensor["apiKey"], "Accept": "application/json"}
        for index, value in enumerate(values):
            timestamp = first_timestamp + timedelta(hours=index)
            client.request(
                "POST",
                "/api/measurements",
                headers=headers,
                json={"value": value, "timestamp": timestamp.isoformat().replace("+00:00", "Z")},
            )
        print(f"{name}: added {missing} measurements")

    client.request("POST", "/api/auth/logout")


def main(argv=None):
    parser = argparse.ArgumentParser(description="Load three demo ML training series through the REST API")
    parser.add_argument("--api-url", default=os.getenv("ML_TRACKER_API_URL", "http://127.0.0.1:5000"))
    parser.add_argument("--username", default=os.getenv("ADMIN_USERNAME", "admin"))
    parser.add_argument("--password", default=os.getenv("ADMIN_PASSWORD"))
    parser.add_argument("--count", type=int, default=20)
    args = parser.parse_args(argv)
    if not args.password:
        parser.error("--password or ADMIN_PASSWORD is required")
    if args.count < 15:
        parser.error("--count must be at least 15")
    try:
        seed(args.api_url, args.username, args.password, args.count)
    except (requests.RequestException, RuntimeError) as error:
        print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
