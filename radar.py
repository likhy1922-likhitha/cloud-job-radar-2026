
import json
import os
import urllib.request
import urllib.parse

SOURCE = (
    "https://raw.githubusercontent.com/"
    "Sarthzk/internship-tracker/main/data/listings.json"
)

TARGET_COMPANIES = {
    "druva", "commvault", "shure", "red hat",
    "digitalocean", "netapp", "f5", "nutanix",
    "cohesity", "kasplo"
}

ROLE_KEYWORDS = [
    "cloud", "linux", "devops", "infrastructure",
    "platform", "site reliability", "sre",
    "systems", "support", "network", "operations",
    "technical", "intern", "graduate", "associate",
    "junior", "engineer"
]

INDIA_KEYWORDS = [
    "india", "hyderabad", "bengaluru",
    "bangalore", "pune", "chennai"
]


def request_json(url, data=None):
    body = None
    headers = {}

    if data is not None:
        body = json.dumps(data).encode("utf-8")
        headers["Content-Type"] = "application/json"

    req = urllib.request.Request(
        url, data=body, headers=headers
    )

    with urllib.request.urlopen(req, timeout=30) as res:
        return json.loads(res.read().decode("utf-8"))


def send_telegram(message):
    token = os.environ["TELEGRAM_BOT_TOKEN"]
    chat_id = os.environ["TELEGRAM_CHAT_ID"]

    url = f"https://api.telegram.org/bot{token}/sendMessage"

    request_json(url, {
        "chat_id": chat_id,
        "text": message,
        "disable_web_page_preview": True
    })


def send_to_sheet(job):
    url = os.environ["SHEETS_WEBHOOK_URL"]
    key = os.environ["SHEETS_WEBHOOK_KEY"]

    separator = "&" if "?" in url else "?"
    url = url + separator + urllib.parse.urlencode({"key": key})

    return request_json(url, job)


def matches(job):
    company = job.get("company", "").lower()
    title = job.get("title", "").lower()
    locations = " ".join(job.get("locations", [])).lower()

    if company not in TARGET_COMPANIES:
        return False

    if job.get("status") != "open":
        return False

    if not any(word in title for word in ROLE_KEYWORDS):
        return False

    if not any(word in locations for word in INDIA_KEYWORDS):
        if not job.get("is_remote", False):
            return False

    return True


def main():
    jobs = request_json(SOURCE)

    found = 0

    for job in jobs:
        if not matches(job):
            continue

        item = {
            "id": job.get("id", ""),
            "company": job.get("company", ""),
            "title": job.get("title", ""),
            "location": ", ".join(job.get("locations", [])),
            "date_posted": job.get("date_posted") or "",
            "batch": (
                (job.get("enrichment") or {}).get("eligible_batches")
                or "Verify"
            ),
            "stipend": (
                (job.get("enrichment") or {}).get("stipend")
                or "Not disclosed"
            ),
            "url": job.get("url", "")
        }

        if not item["id"] or not item["url"]:
            continue

        result = send_to_sheet(item)

        if result.get("status") == "new":
            message = (
                "NEW CLOUD JOB DETECTED\n\n"
                f"Company: {item['company']}\n"
                f"Role: {item['title']}\n"
                f"Location: {item['location']}\n"
                f"Batch: {item['batch']}\n"
                f"Stipend: {item['stipend']}\n\n"
                f"Apply: {item['url']}\n\n"
                "Verify eligibility and paid status before applying."
            )

            send_telegram(message)
            found += 1

    print(f"New matching jobs sent: {found}")


if __name__ == "__main__":
    main()
