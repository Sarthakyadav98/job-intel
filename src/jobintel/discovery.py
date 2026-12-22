"""Find a company's own website, the people or inboxes it publishes, and its job board.

Order of evidence, strongest first:
1. URLs in the listing itself (apply link, links in the description).
2. A guessed domain (name.com / .ai / .io / .co / .dev), accepted only if the page's title
   or site name contains the company's name.

From the site we read a handful of pages (home, careers, jobs, team, about, contact) and keep:
- email addresses published on the company's own domain (role inboxes ranked, junk dropped);
- links to the company's ATS board (Greenhouse, Lever, Ashby), used to confirm the job is live.

Nothing here guesses a person's address. Pattern guesses are a separate, opt-in step.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import urljoin, urlparse

import httpx

from jobintel.sources.http import get
from jobintel.text import company_key, find_emails, title_key

HTML_HEADERS = {"Accept": "text/html,application/xhtml+xml"}

# Hosts that are never the company's own site.
NOT_COMPANY = (
    "himalayas.app",
    "remotive.com",
    "remoteok.com",
    "ycombinator.com",
    "linkedin.com",
    "greenhouse.io",
    "lever.co",
    "ashbyhq.com",
    "workable.com",
    "wellfound.com",
    "angel.co",
    "indeed.com",
    "glassdoor.com",
    "github.com",
    "gitlab.com",
    "twitter.com",
    "x.com",
    "youtube.com",
    "medium.com",
    "google.com",
    "forms.gle",
    "calendly.com",
    "bit.ly",
    "notion.so",
    "notion.site",
    "typeform.com",
    "builtin.com",
    "facebook.com",
    "instagram.com",
    "apple.com",
    "goo.gl",
    "tally.so",
    "workatastartup.com",
    "breezy.hr",
    "recruitee.com",
    "personio.de",
    "personio.com",
    "smartrecruiters.com",
    "bamboohr.com",
    "jobs.ashbyhq.com",
)

_URL = re.compile(r"https?://[^\s\"'<>)]+", re.I)
_HREF = re.compile(r"""href\s*=\s*["']([^"'#]+)["']""", re.I)
_TITLE = re.compile(r"<title[^>]*>(.*?)</title>", re.I | re.S)
_SITE_NAME = re.compile(r"""property=["']og:site_name["']\s+content=["']([^"']+)""", re.I)
_PAGE_HINT = re.compile(r"career|jobs|join|hiring|team|about|contact|people|work-with-us", re.I)

_BOARD_PATTERNS = [
    (
        "greenhouse",
        re.compile(r"(?:boards|job-boards)(?:\.eu)?\.greenhouse\.io/(?:embed/job_board\?for=)?([\w-]+)", re.I),
    ),
    ("greenhouse", re.compile(r"boards-api\.greenhouse\.io/v1/boards/([\w-]+)", re.I)),
    ("lever", re.compile(r"jobs(?:\.eu)?\.lever\.co/([\w.-]+)", re.I)),
    ("ashby", re.compile(r"jobs\.ashbyhq\.com/([\w.%-]+)", re.I)),
]
_BOARD_STOPWORDS = {"embed", "api", "v1", "jobs", "job_board"}

_JUNK_LOCAL = re.compile(
    r"^(?:no-?reply|do-?not-?reply|support|help|privacy|press|media|sales|billing|legal|abuse|security|"
    r"partners?|marketing|unsubscribe|dpo|gdpr|accounts?|invoices?|finance|compliance|webmaster|admin|"
    r"postmaster|newsletter|feedback|example|user|name|you|email)$",
    re.I,
)
_RANKS = [
    (re.compile(r"^(?:founders?|ceo|cto|coo)$", re.I), 1),
    (re.compile(r"^(?:hiring|jobs|careers?|talent|recruit\w*|people|hr|join|work)$", re.I), 2),
    (re.compile(r"^(?:team|hello|hi|hey)$", re.I), 3),
    (re.compile(r"^(?:contact|info|office|general)$", re.I), 4),
]


def registrable_domain(host: str) -> str:
    host = host.lower().split(":")[0].removeprefix("www.")
    parts = host.split(".")
    if len(parts) >= 3 and parts[-2] in {"co", "com", "org", "net", "ac", "gov"} and len(parts[-1]) == 2:
        return ".".join(parts[-3:])
    return ".".join(parts[-2:])


def is_company_host(host: str) -> bool:
    host = host.lower()
    return bool(host) and not any(host == d or host.endswith("." + d) for d in NOT_COMPANY)


def domains_from_text(*texts: str | None) -> list[str]:
    seen: dict[str, None] = {}
    for text in texts:
        for url in _URL.findall(text or ""):
            host = urlparse(url).hostname or ""
            if is_company_host(host):
                seen[registrable_domain(host)] = None
    return list(seen)


def guessed_domains(company_name: str) -> list[str]:
    base = company_key(company_name).replace("-", "")
    if len(base) < 3:
        return []
    return [f"{base}.{tld}" for tld in ("com", "ai", "io", "co", "dev")]


def site_matches(html: str, company_name: str) -> bool:
    """The page names the company in its <title> or og:site_name."""
    title = " ".join(m.lower() for m in _TITLE.findall(html[:20000]) + _SITE_NAME.findall(html[:20000]))
    tokens = [t for t in company_key(company_name).split("-") if len(t) >= 3]
    squashed = re.sub(r"[^a-z0-9]", "", title)
    return bool(tokens) and ("".join(tokens) in squashed or all(t in title for t in tokens))


def email_rank(email: str) -> int | None:
    """Lower is better; None means don't use it. Personal-looking addresses rank 0."""
    local = email.split("@", 1)[0]
    if _JUNK_LOCAL.match(local) or len(local) < 2:
        return None
    for pattern, rank in _RANKS:
        if pattern.match(local):
            return rank
    return 0 if re.fullmatch(r"[a-z]+(?:[._-][a-z]+)?", local) else 5


@dataclass(frozen=True)
class BoardRef:
    kind: str
    org: str


def find_boards(text: str) -> list[BoardRef]:
    refs: dict[tuple[str, str], None] = {}
    for kind, pattern in _BOARD_PATTERNS:
        for org in pattern.findall(text):
            org = org.strip("/").split("?")[0]
            if org and org.lower() not in _BOARD_STOPWORDS:
                refs[(kind, org)] = None
    return [BoardRef(kind, org) for kind, org in refs]


@dataclass
class SiteFindings:
    domain: str | None = None
    pages: list[str] = field(default_factory=list)
    emails: list[tuple[str, int, str]] = field(default_factory=list)  # (email, rank, page url)
    boards: list[BoardRef] = field(default_factory=list)


def _fetch(client: httpx.Client, url: str) -> str | None:
    try:
        r = get(client, url, headers=HTML_HEADERS, retries=1)
    except httpx.HTTPError:
        return None
    if r.status_code != 200 or "html" not in r.headers.get("content-type", "html"):
        return None
    return r.text[:400_000]


def explore_site(
    client: httpx.Client,
    company_name: str,
    candidate_domains: list[str],
    *,
    max_pages: int = 5,
) -> SiteFindings:
    findings = SiteFindings()
    tried: list[tuple[str, bool]] = [(d, False) for d in candidate_domains] + [
        (d, True) for d in guessed_domains(company_name) if d not in candidate_domains
    ]
    for domain, guessed in tried:
        home_url = f"https://{domain}/"
        home = _fetch(client, home_url)
        if home is None or (guessed and not site_matches(home, company_name)):
            continue
        findings.domain = domain
        pages = {home_url: home}
        links = []
        for href in _HREF.findall(home):
            url = urljoin(home_url, href)
            host = urlparse(url).hostname or ""
            if registrable_domain(host) == domain and _PAGE_HINT.search(urlparse(url).path):
                links.append(url.split("#")[0])
            if find_boards(url):
                findings.boards.extend(find_boards(url))
        for url in list(dict.fromkeys(links))[: max_pages - 1]:
            html = _fetch(client, url)
            if html:
                pages[url] = html
        for url, html in pages.items():
            findings.pages.append(url)
            findings.boards.extend(find_boards(html))
            for email in find_emails(html):
                if registrable_domain(email.split("@", 1)[1]) != domain:
                    continue
                rank = email_rank(email)
                if rank is not None and email not in {e for e, _, _ in findings.emails}:
                    findings.emails.append((email, rank, url))
        break
    findings.boards = list(dict.fromkeys(findings.boards))
    findings.emails.sort(key=lambda e: e[1])
    return findings


# ---------------------------------------------------------------- job board lookup


@dataclass(frozen=True)
class BoardJob:
    title: str
    url: str


def list_board(client: httpx.Client, ref: BoardRef) -> list[BoardJob] | None:
    """All open jobs on a company's ATS board, or None if the board can't be read."""
    try:
        if ref.kind == "greenhouse":
            r = get(client, f"https://boards-api.greenhouse.io/v1/boards/{ref.org}/jobs")
            if r.status_code != 200:
                return None
            return [BoardJob(j.get("title", ""), j.get("absolute_url", "")) for j in r.json().get("jobs", [])]
        if ref.kind == "lever":
            r = get(client, f"https://api.lever.co/v0/postings/{ref.org}", params={"mode": "json"})
            if r.status_code != 200:
                return None
            return [BoardJob(j.get("text", ""), j.get("hostedUrl", "")) for j in r.json()]
        if ref.kind == "ashby":
            r = get(client, f"https://api.ashbyhq.com/posting-api/job-board/{ref.org}")
            if r.status_code != 200:
                return None
            return [BoardJob(j.get("title", ""), j.get("jobUrl", "")) for j in r.json().get("jobs", [])]
    except (httpx.HTTPError, ValueError):
        return None
    return None


def match_title(title: str, jobs: list[BoardJob]) -> BoardJob | None:
    """Exact normalised-title match first, then the best token overlap of at least 60%."""
    want = title_key(title)
    for job in jobs:
        if title_key(job.title) == want:
            return job
    want_tokens = set(want.split("-"))
    best, best_score = None, 0.0
    for job in jobs:
        tokens = set(title_key(job.title).split("-"))
        if not tokens:
            continue
        score = len(want_tokens & tokens) / len(want_tokens | tokens)
        if score > best_score:
            best, best_score = job, score
    return best if best_score >= 0.6 else None
