
import os
import json
import urllib.error
import urllib.request
import urllib.parse
import hashlib
from datetime import datetime, timezone

FEED_URL = (
    "https://raw.githubusercontent.com/"
    "Sarthzk/internship-tracker/main/data/listings.json"
)

COMPANY_SOURCES_FILE = "company_sources.json"

TARGET_COMPANIES = [
    "druva", "commvault", "shure", "red hat",
    "digitalocean", "netapp", "f5", "nutanix",
    "cohesity", "kasplo"
]

ROLE_KEYWORDS = [
    "cloud", "linux", "devops", "infrastructure",
    "platform", "site reliability", "sre",
    "systems", "support", "network", "operations",
    "technical", "intern", "graduate", "associate",
    "junior", "engineer"
]

LOCATION_KEYWORDS = [
    "india", "hyderabad", "bengaluru", "bangalore",
    "pune", "chennai", "remote"
]

REQUIRED_ENV_VARS = (
    "SHEETS_WEBHOOK_URL",
    "SHEETS_WEBHOOK_KEY",
    "TELEGRAM_BOT_TOKEN",
    "TELEGRAM_CHAT_ID",
)


def fetch_json(url):
    request = urllib.request.Request(
        url, headers={"User-Agent": "CloudJobRadar"}
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.loads(response.read().decode("utf-8"))


def fetch_greenhouse_jobs(api_url, company_name):
    data = fetch_json(api_url)
    jobs = data.get("jobs", [])
    normalized = []

    for item in jobs:
        location_data = item.get("location") or {}
        location = location_data.get("name", "")

        normalized.append({
            "id": f"{company_name.lower()}-{item.get('id')}",
            "company_name": company_name,
            "title": item.get("title", ""),
            "url": item.get("absolute_url", ""),
            "location": location,
            "date_posted": "Not disclosed",
            "terms": [],
            "stipend": "Not disclosed",
            "active": True
        })

    return normalized


def fetch_official_company_jobs():
    if not os.path.exists(COMPANY_SOURCES_FILE):
        print("company_sources.json not found. Skipping official sources.")
        return []

    with open(COMPANY_SOURCES_FILE, "r", encoding="utf-8") as file:
        config = json.load(file)

    all_jobs = []

    for company in config.get("companies", []):
        if not company.get("enabled"):
            continue

        if company.get("source_type") == "greenhouse":
            api_url = company.get("api_url")
            company_name = company.get("name", "Unknown")

            if not api_url:
                continue

            try:
                jobs = fetch_greenhouse_jobs(api_url, company_name)
                all_jobs.extend(jobs)
                print(
                    f"{company_name}: fetched {len(jobs)} official jobs."
                )
            except Exception as error:
                print(f"{company_name} source error: {error}")

    return all_jobs


def send_telegram(message):
    token = os.environ["TELEGRAM_BOT_TOKEN"]
    chat_id = os.environ["TELEGRAM_CHAT_ID"]

    url = f"https://api.telegram.org/bot{token}/sendMessage"
    data = urllib.parse.urlencode({
        "chat_id": chat_id,
        "text": message
    }).encode()

    request = urllib.request.Request(url, data=data)
    with urllib.request.urlopen(request, timeout=30) as response:
        result = json.loads(response.read().decode())

    if not result.get("ok"):
        raise RuntimeError("Telegram message could not be sent")


def send_to_sheet(job):
    webhook = os.environ["SHEETS_WEBHOOK_URL"]
    key = os.environ["SHEETS_WEBHOOK_KEY"]

    url = webhook + "?" + urllib.parse.urlencode({"key": key})
    data = json.dumps(job).encode("utf-8")

    request = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST"
    )

    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            result = json.loads(response.read().decode())
    except urllib.error.HTTPError as error:
        if error.code == 403:
            return "forbidden"
        raise

    return result.get("status")


def normalize_listings(data):
    if isinstance(data, list):
        return data

    if isinstance(data, dict):
        for key in ("listings", "jobs", "data"):
            if isinstance(data.get(key), list):
                return data[key]

    raise ValueError("Unexpected job feed format")


def main():
    print("Cloud Job Radar started.")

    missing = [
        name for name in REQUIRED_ENV_VARS if not os.environ.get(name)
    ]
    if missing:
        print(
            "Missing required configuration: "
            + ", ".join(missing)
            + ". Skipping job radar."
        )
        return

    data = fetch_json(FEED_URL)
    listings = normalize_listings(data)

    official_jobs = fetch_official_company_jobs()
    listings.extend(official_jobs)

    print(f"Checking {len(listings)} total listings.")

    matched = 0

    for item in listings:
        company = str(
            item.get("company_name") or item.get("company") or ""
        )
        title = str(item.get("title") or "")
        url = str(item.get("url") or "")

        if not company or not title or not url:
            continue

        if item.get("active") is False:
            continue

        if not any(name in company.lower() for name in TARGET_COMPANIES):
            continue

        if not any(word in title.lower() for word in ROLE_KEYWORDS):
            continue

        locations = item.get("locations", item.get("location", ""))
        if isinstance(locations, list):
            location = ", ".join(str(x) for x in locations)
        else:
            location = str(locations)

        if location and not any(
            word in location.lower() for word in LOCATION_KEYWORDS
        ):
            continue

        job_id = str(item.get("id") or hashlib.sha256(
            url.encode()
        ).hexdigest()[:16])

        posted = item.get("date_posted", "")
        if isinstance(posted, (int, float)):
            posted = datetime.fromtimestamp(
                posted, timezone.utc
            ).strftime("%Y-%m-%d")
        elif not posted:
            posted = "Not disclosed"

        terms = item.get("terms", [])
        batch = ", ".join(terms) if isinstance(terms, list) else str(terms)
        stipend = item.get("stipend") or "Not disclosed"

        job = {
            "id": job_id,
            "company": company,
            "title": title,
            "location": location or "Not disclosed",
            "date_posted": posted,
            "batch": batch or "Verify",
            "stipend": stipend,
            "url": url
        }

        status = send_to_sheet(job)

        if status == "new":
            message = (
                "NEW CLOUD JOB FOUND!\n\n"
                f"Company: {company}\n"
                f"Role: {title}\n"
                f"Location: {job['location']}\n"
                f"Posted: {posted}\n"
                f"Batch: {job['batch']}\n"
                f"Stipend: {stipend}\n\n"
                f"Apply here: {url}"
            )
            send_telegram(message)
            matched += 1
            print(f"New job: {company} - {title}")

        elif status == "duplicate":
            print(f"Already tracked: {company} - {title}")

        elif status == "forbidden":
            print(
                "Sheets webhook returned HTTP 403; check that the Apps Script "
                "deployment allows access to anyone."
            )

        else:
            print(f"Sheets response: {status}")

    print(f"Finished. New matching jobs: {matched}")


if __name__ == "__main__":
    main()
