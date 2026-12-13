import time

import requests

USER_AGENT = "chess-analyser/0.1 (personal game analysis; https://github.com/)"


def make_session():
    session = requests.Session()
    session.headers["User-Agent"] = USER_AGENT
    return session


def get_with_retry(session, url, retries=5, **kwargs):
    """GET that backs off on HTTP 429 / 5xx (both APIs rate-limit)."""
    delay = 5
    for attempt in range(retries):
        resp = session.get(url, timeout=60, **kwargs)
        if resp.status_code == 429 or resp.status_code >= 500:
            if attempt == retries - 1:
                resp.raise_for_status()
            time.sleep(delay)
            delay *= 2
            continue
        resp.raise_for_status()
        return resp
    raise RuntimeError("unreachable")


def opening_family(name):
    """'Sicilian Defense: Najdorf Variation' -> 'Sicilian Defense'."""
    if not name:
        return "Unknown"
    return name.split(":")[0].split(",")[0].strip()
