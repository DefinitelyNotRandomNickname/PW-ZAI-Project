import argparse
import math
import os
import random
import sys
import time
from datetime import datetime, timedelta, timezone

import requests


def parse_timestamp(value):
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as error:
        raise argparse.ArgumentTypeError("expected an ISO 8601 date-time") from error
    if parsed.tzinfo is None:
        raise argparse.ArgumentTypeError("timestamp must include a time zone")
    return parsed.astimezone(timezone.utc)


def format_timestamp(value):
    return value.isoformat().replace("+00:00", "Z")


def generated_value(index, args):
    if args.mode == "random":
        return random.uniform(args.minimum, args.maximum)
    center = (args.minimum + args.maximum) / 2
    amplitude = (args.maximum - args.minimum) / 2
    value = center + amplitude * math.sin(2 * math.pi * index / args.period)
    if args.noise:
        value += random.uniform(-args.noise, args.noise)
    return min(args.maximum, max(args.minimum, value))


def send_measurement(api_url, api_key, value, timestamp, timeout=10):
    response = requests.post(
        f"{api_url.rstrip('/')}/api/measurements",
        headers={"X-API-Key": api_key, "Accept": "application/json"},
        json={"value": value, "timestamp": format_timestamp(timestamp)},
        timeout=timeout,
    )
    if response.status_code == 201:
        return response.json()
    try:
        problem = response.json()
        detail = problem.get("detail") or problem.get("title") or response.text
        errors = problem.get("errors", [])
        if errors:
            detail += ": " + "; ".join(f"{item['field']} {item['message']}" for item in errors)
    except ValueError:
        detail = response.text or response.reason
    raise RuntimeError(f"API rejected the measurement ({response.status_code}): {detail}")


def build_parser():
    parser = argparse.ArgumentParser(description="Send generated ML metrics to the tracker API")
    parser.add_argument("--api-url", default=os.getenv("ML_TRACKER_API_URL", "http://127.0.0.1:5000"))
    parser.add_argument("--api-key", default=os.getenv("ML_TRACKER_API_KEY"))
    parser.add_argument("--count", type=int, default=1)
    parser.add_argument("--interval", type=float, default=0, help="Seconds between requests")
    parser.add_argument("--mode", choices=("random", "sine"), default="random")
    parser.add_argument("--minimum", type=float, default=0)
    parser.add_argument("--maximum", type=float, default=100)
    parser.add_argument("--period", type=float, default=20, help="Sine period in samples")
    parser.add_argument("--noise", type=float, default=0)
    parser.add_argument("--start", type=parse_timestamp, help="First historical timestamp (ISO 8601)")
    parser.add_argument("--step", type=float, default=60, help="Historical timestamp step in seconds")
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    if not args.api_key:
        parser.error("--api-key or ML_TRACKER_API_KEY is required")
    if args.count < 1:
        parser.error("--count must be positive")
    if args.interval < 0 or args.step <= 0 or args.period <= 0:
        parser.error("--interval cannot be negative; --step and --period must be positive")
    if args.minimum >= args.maximum:
        parser.error("--minimum must be lower than --maximum")

    for index in range(args.count):
        timestamp = args.start + timedelta(seconds=index * args.step) if args.start else datetime.now(timezone.utc)
        value = round(generated_value(index, args), 6)
        try:
            result = send_measurement(args.api_url, args.api_key, value, timestamp)
        except (requests.RequestException, RuntimeError) as error:
            print(error, file=sys.stderr)
            return 1
        print(f"{result['timestamp']}  {result['value']}")
        if args.interval and index + 1 < args.count:
            time.sleep(args.interval)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
