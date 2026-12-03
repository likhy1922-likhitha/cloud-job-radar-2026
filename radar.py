
import os
import re
import json
import html
import hashlib
import urllib.error
import urllib.request
import urllib.parse
from datetime import datetime, timezone
from html.parser import HTMLParser

FEED_URL = (
    "https://raw.githubusercontent.com/"
    "Sarthzk/internship-tracker/main/data/listings.json"
)

COMPANY_SOURCES_FILE = "company_sources.json"

# Strict title-based filter: only Cloud / Infrastructure / Operations roles.
# Generic words such as "engineer", "support", "intern" or "technical"
# are deliberately NOT sufficient by themselves.
CLOUD_ROLE_PATTERNS = [
    r"\bcloud\b.*\b(engineer|support|operations?|administrator|admin|architect|specialist|associate|intern|trainee|analyst|technician)\b",
    r"\b(engineer|support|operations?|administrator|admin|architect|specialist|associate|intern|trainee|analyst|technician)\b.*\bcloud\b",
    r"\b(aws|azure|gcp)\b.*\b(engineer|support|operations?|administrator|admin|architect|specialist|associate|intern|trainee)\b",
    r"\bdevops\b",
    r"\bsite reliability\b",
    r"\bsre\b",
    r"\binfrastructure\b.*\b(engineer|support|operations?|administrator|admin|specialist|associate|intern|trainee|analyst|technician)\b",
    r"\b(engineer|support|operations?|administrator|admin|specialist|associate|intern|trainee|analyst|technician)\b.*\binfrastructure\b",
    r"\blinux\b.*\b(engineer|support|operations?|administrator|admin|specialist|associate|intern|trainee|analyst|technician)\b",
    r"\b(engineer|support|operations?|administrator|admin|specialist|associate|intern|trainee|analyst|technician)\b.*\blinux\b",
    r"\bsystems? (?:administrator|admin|engineer|support|operations?)\b",
    r"\bplatform (?:engineer|operations?|support|administrator|admin)\b",
    r"\bnetwork (?:engineer|administrator|admin|operations?|support)\b",
    r"\bnoc\b",
    r"\bstorage (?:engineer|administrator|admin|support|operations?)\b",
    r"\bbackup (?:engineer|administrator|admin|support|operations?)\b",
]

# Reject these even if a Cloud/Infrastructure keyword also appears.
EXCLUDED_ROLE_PATTERNS = [
    r"\bsoftware\b",
    r"\bdeveloper\b",
    r"\bprogrammer\b",
    r"\bsecurity\b",
    r"\bfrontend\b",
    r"\bfront[- ]end\b",
    r"\bbackend\b",
    r"\bback[- ]end\b",
    r"\bfull[- ]stack\b",
    r"\bweb developer\b",
    r"\bmobile (?:app )?developer\b",
    r"\bapplication developer\b",
    r"\bdata scientist\b",
    r"\bdata analyst\b",
    r"\bmachine learning\b",
    r"\bai engineer\b",
    r"\bqa\b",
    r"\bquality assurance\b",
    r"\btest engineer\b",
    r"\bcybersecurity\b",
    r"\bcyber security\b",
    r"\binformation security\b",
    r"\bsoc analyst\b",
    r"\bpenetration test\b",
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


class PageParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = []
        self.json_scripts = []
        self.in_json_script = False
        self.current_script = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)

        if tag == "a" and attrs.get("href"):
            self.links.append(attrs["href"])

        if tag == "script":
            if "ld+json" in attrs.get("type", "").lower():
                self.in_json_script = True
                self.current_script = []

    def handle_data(self, data):
        if self.in_json_script:
            self.current_script.append(data)

    def handle_endtag(self, tag):
        if tag == "script" and self.in_json_script:
            self.json_scripts.append("".join(self.current_script))
            self.current_script = []
            self.in_json_script = False


def fetch_text(url, method="GET", payload=None):
    data = None
    headers = {"User-Agent": "Mozilla/5.0 CloudJobRadar/2.0"}

    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
        headers["Accept"] = "application/json"

    request = urllib.request.Request(
        url, data=data, headers=headers, method=method
    )

    with urllib.request.urlopen(request, timeout=40) as response:
        return response.read().decode("utf-8", errors="replace")


def fetch_json(url):
    return json.loads(fetch_text(url))


def parse_page(url):
    source = fetch_text(url)
    parser = PageParser()
    parser.feed(source)

    structured_data = []

    for script in parser.json_scripts:
        try:
            structured_data.append(json.loads(script))
        except json.JSONDecodeError:
            continue

    return parser.links, structured_data


def extract_jsonld_jobs(data, company_name, base_url):
    results = []

    def walk(value):
        if isinstance(value, list):
            for entry in value:
                walk(entry)

        elif isinstance(value, dict):
            job_type = value.get("@type", "")
            types = job_type if isinstance(job_type, list) else [job_type]

            if "JobPosting" in types:
                location = value.get("jobLocation", "")
                if isinstance(location, list):
                    location = ", ".join(
                        str(x.get("address", {}).get("addressLocality", ""))
                        for x in location if isinstance(x, dict)
                    )
                elif isinstance(location, dict):
                    address = location.get("address", {})
                    if isinstance(address, dict):
                        location = ", ".join(
                            str(address.get(k, ""))
                            for k in ("addressLocality", "addressRegion",
                                      "addressCountry")
                            if address.get(k)
                        )

                job_url = value.get("url") or base_url

                results.append({
                    "id": value.get("identifier", {}).get("value")
                    if isinstance(value.get("identifier"), dict)
                    else None,
                    "company_name": company_name,
                    "title": value.get("title", ""),
                    "url": urllib.parse.urljoin(base_url, job_url),
                    "location": location,
                    "date_posted": value.get("datePosted", ""),
                    "description": value.get("description", ""),
                    "active": True
                })

            for child in value.values():
                if isinstance(child, (dict, list)):
                    walk(child)

    walk(data)
    return results


def fetch_greenhouse_jobs(api_url, company_name):
    data = fetch_json(api_url)
    results = []

    for item in data.get("jobs", []):
        location = (item.get("location") or {}).get("name", "")

        results.append({
            "id": f"{company_name.lower()}-{item.get('id')}",
            "company_name": company_name,
            "title": item.get("title", ""),
            "url": item.get("absolute_url", ""),
            "location": location,
            "date_posted": item.get("first_published", ""),
            "description": item.get("content", ""),
            "active": True
        })

    return results


def fetch_workday_jobs(company):
    tenant = company["tenant"]
    cluster = company["cluster"]
    site = company["site"]

    endpoint = (
        f"https://{tenant}.{cluster}.myworkdayjobs.com/"
        f"wday/cxs/{tenant}/{site}/jobs"
    )

    results = []
    offset = 0
    limit = 20

    while True:
        payload = {
            "appliedFacets": {},
            "limit": limit,
            "offset": offset,
            "searchText": ""
        }

        data = json.loads(
            fetch_text(endpoint, method="POST", payload=payload)
        )

        postings = data.get("jobPostings", [])

        for item in postings:
            external_path = item.get("externalPath", "")
            location = item.get("locationsText", "")

            results.append({
                "id": f"{tenant}-{item.get('bulletFields', [''])[0]}",
                "company_name": company["name"],
                "title": item.get("title", ""),
                "url": urllib.parse.urljoin(
                    f"https://{tenant}.{cluster}.myworkdayjobs.com",
                    external_path
                ),
                "location": location,
                "date_posted": item.get("postedOn", ""),
                "description": "",
                "active": True
            })

        if len(postings) < limit:
            break

        offset += limit

    return results


def fetch_icims_jobs(careers_url, company_name):
    links, _ = parse_page(careers_url)
    results = []
    visited = set()

    for link in links:
        absolute = urllib.parse.urljoin(careers_url, link)

        if "icims.com" not in absolute.lower():
            continue

        if "/jobs/" not in absolute.lower():
            continue

        match = re.search(r"/jobs/(\d+)", absolute)
        if not match:
            continue

        job_url = absolute.split("?")[0]

        if job_url in visited:
            continue

        visited.add(job_url)

        try:
            _, structured_data = parse_page(job_url)

            for data in structured_data:
                results.extend(
                    extract_jsonld_jobs(data, company_name, job_url)
                )
        except Exception as error:
            print(f"iCIMS detail error for {company_name}: {error}")

    return results


def fetch_auto_jobs(company):
    careers_url = company.get("careers_url")
    if not careers_url:
        return []

    links, structured_data = parse_page(careers_url)
    results = []

    for data in structured_data:
        results.extend(
            extract_jsonld_jobs(
                data, company["name"], careers_url
            )
        )

    if results:
        return results

    greenhouse_boards = set()
    workday_pages = set()
    icims_pages = set()

    for link in links:
        absolute = urllib.parse.urljoin(careers_url, link)

        gh = re.search(
            r"(?:job-boards|boards)\.greenhouse\.io/([^/?#]+)",
            absolute
        )
        if gh:
            greenhouse_boards.add(gh.group(1))

        if "myworkdayjobs.com" in absolute.lower():
            workday_pages.add(absolute)

        if "icims.com" in absolute.lower():
            icims_pages.add(absolute)

    for board in greenhouse_boards:
        api = (
            "https://boards-api.greenhouse.io/v1/boards/"
            + board + "/jobs?content=true"
        )
        results.extend(fetch_greenhouse_jobs(api, company["name"]))

    for page in workday_pages:
        match = re.search(
            r"https://([^.]+)\.(wd\d+)\.myworkdayjobs\.com/([^/?#]+)",
            page
        )
        if not match:
            continue

        tenant, cluster, site = match.groups()

        workday_config = {
            "name": company["name"],
            "tenant": tenant,
            "cluster": cluster,
            "site": site
        }
        results.extend(fetch_workday_jobs(workday_config))

    for page in icims_pages:
        results.extend(fetch_icims_jobs(page, company["name"]))

    return results


def fetch_company_jobs():
    with open(COMPANY_SOURCES_FILE, "r", encoding="utf-8") as file:
        config = json.load(file)

    all_jobs = []

    for company in config.get("companies", []):
        if not company.get("enabled"):
            continue

        name = company.get("name", "Unknown")
        source_type = company.get("source_type", "auto")

        try:
            if source_type == "greenhouse":
                jobs = fetch_greenhouse_jobs(
                    company["api_url"], name
                )

            elif source_type == "workday":
                jobs = fetch_workday_jobs(company)

            elif source_type == "icims":
                jobs = fetch_icims_jobs(
                    company["careers_url"], name
                )

            elif source_type == "auto":
                jobs = fetch_auto_jobs(company)

            else:
                print(f"{name}: source type not configured.")
                continue

            all_jobs.extend(jobs)
            print(f"{name}: fetched {len(jobs)} jobs.")

        except Exception as error:
            print(f"{name}: source error: {error}")

    return all_jobs


def normalize_listings(data):
    if isinstance(data, list):
        return data

    if isinstance(data, dict):
        for key in ("listings", "jobs", "data"):
            if isinstance(data.get(key), list):
                return data[key]

    raise ValueError("Unexpected job feed format")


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


def main():
    print("Cloud Job Radar V2 started.")

    missing = [
        name for name in REQUIRED_ENV_VARS
        if not os.environ.get(name)
    ]

    if missing:
        print("Missing required configuration: " + ", ".join(missing))
        return

    listings = []

    try:
        feed_data = fetch_json(FEED_URL)
        listings.extend(normalize_listings(feed_data))
        print(f"Original feed: {len(listings)} listings.")
    except Exception as error:
        print(f"Original feed error: {error}")

    try:
        official_jobs = fetch_company_jobs()
        listings.extend(official_jobs)
    except Exception as error:
        print(f"Company source loading error: {error}")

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

        searchable_title = re.sub(r"\\s+", " ", title.lower()).strip()

        # A matching title is required. Description-only keyword matches are
        # ignored so generic software jobs mentioning cloud are not included.
        if any(
            re.search(pattern, searchable_title)
            for pattern in EXCLUDED_ROLE_PATTERNS
        ):
            continue

        if not any(
            re.search(pattern, searchable_title)
            for pattern in CLOUD_ROLE_PATTERNS
        ):
            continue

        locations = item.get("locations", item.get("location", ""))

        if isinstance(locations, list):
            location = ", ".join(str(x) for x in locations)
        else:
            location = str(locations or "")

        if location and not any(
            word in location.lower() for word in LOCATION_KEYWORDS
        ):
            continue

        job_id = str(item.get("id") or hashlib.sha256(
            url.encode()
        ).hexdigest()[:16])

        posted = item.get("date_posted", "") or "Not disclosed"

        if isinstance(posted, (int, float)):
            posted = datetime.fromtimestamp(
                posted, timezone.utc
            ).strftime("%Y-%m-%d")

        job = {
            "id": job_id,
            "company": company,
            "title": title,
            "location": location or "Not disclosed",
            "date_posted": posted,
            "batch": "Verify",
            "stipend": "Not disclosed",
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
                "Batch: Verify\n"
                "Stipend: Not disclosed\n\n"
                f"Apply here: {url}"
            )

            send_telegram(message)
            matched += 1
            print(f"New job: {company} - {title}")

        elif status == "duplicate":
            print(f"Already tracked: {company} - {title}")

        elif status == "forbidden":
            print("Sheets webhook returned HTTP 403.")

        else:
            print(f"Sheets response: {status}")

    print(f"Finished. New matching jobs: {matched}")


if __name__ == "__main__":
    main()
