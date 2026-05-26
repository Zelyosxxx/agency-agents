import re
from dataclasses import dataclass


@dataclass
class JobResult:
    job_id: str
    title: str
    company: str
    location: str
    salary: str
    job_url: str
    apply_url: str
    description: str


def parse_job_id_from_url(url: str) -> str:
    match = re.search(r"jk=([a-f0-9]+)", url)
    if match:
        return match.group(1)
    parts = url.rstrip("/").split("/")
    return parts[-1] if parts else url


def parse_search_results(markdown_text: str) -> list[dict]:
    """Parse the markdown output from Indeed MCP search_jobs into structured dicts."""
    jobs = []
    current_job = {}

    for line in markdown_text.split("\n"):
        line = line.strip()

        if line.startswith("###") or (line.startswith("[") and "](" in line):
            if current_job.get("title"):
                jobs.append(current_job)
                current_job = {}

            title_match = re.search(r"\[(.+?)\]\((.+?)\)", line)
            if title_match:
                current_job["title"] = title_match.group(1)
                current_job["job_url"] = title_match.group(2)
                current_job["job_id"] = parse_job_id_from_url(title_match.group(2))

        elif line.startswith("**Company"):
            current_job["company"] = re.sub(r"\*\*Company[:\s]*\*\*\s*", "", line)
        elif line.startswith("**Location"):
            current_job["location"] = re.sub(r"\*\*Location[:\s]*\*\*\s*", "", line)
        elif line.startswith("**Salary") or line.startswith("**Pay"):
            current_job["salary"] = re.sub(r"\*\*(Salary|Pay)[:\s]*\*\*\s*", "", line)
        elif "apply" in line.lower() and "http" in line:
            url_match = re.search(r"(https?://[^\s\)]+)", line)
            if url_match:
                current_job["apply_url"] = url_match.group(1)
        elif line.startswith("**Entreprise"):
            current_job["company"] = re.sub(r"\*\*Entreprise[:\s]*\*\*\s*", "", line)
        elif line.startswith("**Lieu"):
            current_job["location"] = re.sub(r"\*\*Lieu[:\s]*\*\*\s*", "", line)
        elif line.startswith("**Salaire"):
            current_job["salary"] = re.sub(r"\*\*Salaire[:\s]*\*\*\s*", "", line)

    if current_job.get("title"):
        jobs.append(current_job)

    for job in jobs:
        job.setdefault("job_id", "")
        job.setdefault("title", "")
        job.setdefault("company", "Unknown")
        job.setdefault("location", "")
        job.setdefault("salary", "")
        job.setdefault("job_url", "")
        job.setdefault("apply_url", job.get("job_url", ""))
        job.setdefault("description", "")

    return jobs


def parse_job_details(markdown_text: str) -> dict:
    """Parse the markdown output from Indeed MCP get_job_details into a dict."""
    details = {"description": markdown_text}

    title_match = re.search(r"^#\s+(.+)", markdown_text, re.MULTILINE)
    if title_match:
        raw = title_match.group(1).strip()
        link_match = re.search(r"\[(.+?)\]", raw)
        details["title"] = link_match.group(1) if link_match else raw

    for pattern, key in [
        (r"\*\*Company[:\s]*\*\*\s*(.+)", "company"),
        (r"\*\*Entreprise[:\s]*\*\*\s*(.+)", "company"),
        (r"\*\*Location[:\s]*\*\*\s*(.+)", "location"),
        (r"\*\*Lieu[:\s]*\*\*\s*(.+)", "location"),
        (r"\*\*(Salary|Salaire|Pay)[:\s]*\*\*\s*(.+)", "salary"),
    ]:
        match = re.search(pattern, markdown_text)
        if match:
            details[key] = match.group(match.lastindex).strip()

    return details
