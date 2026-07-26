from __future__ import annotations

import hashlib
import re
import time
from datetime import datetime, timedelta, timezone
from email import policy
from email.parser import BytesParser
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple
from urllib.parse import urlparse

import pandas as pd
from bs4 import BeautifulSoup, Tag
from dateutil.relativedelta import relativedelta

PARSER_VERSION = "1.1.0"

COMMENT_COLUMNS = [
    "row_number",
    "comment_id",
    "comment_id_is_generated",
    "parent_comment_id",
    "comment_type",
    "author_username",
    "author_profile_url",
    "author_avatar_url",
    "author_is_verified",
    "author_is_post_owner",
    "comment_text",
    "published_time_text",
    "published_at",
    "published_year",
    "published_month",
    "published_day",
    "date_is_derived",
    "like_count_display",
    "like_count",
    "reply_count_display",
    "reply_count",
    "word_count",
    "character_count",
    "contains_url",
    "hashtag_count",
    "mention_count",
    "comment_url",
    "post_shortcode",
    "post_url",
    "source_mode",
    "source_filename",
]


def normalize_space(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def parse_human_count(value: Any) -> Optional[int]:
    text = normalize_space(value).lower().replace(" ", "")
    if not text:
        return None
    match = re.search(r"(-?\d+(?:[.,]\d+)?)\s*([kmb]?)", text)
    if not match:
        return None
    number_text = match.group(1)
    suffix = match.group(2)
    if suffix:
        number_text = number_text.replace(",", ".")
    else:
        # Treat separators as thousands for plain integer counts.
        if number_text.count(",") + number_text.count(".") == 1:
            sep = "," if "," in number_text else "."
            right = number_text.split(sep, 1)[1]
            if len(right) == 3:
                number_text = number_text.replace(sep, "")
            else:
                number_text = number_text.replace(",", ".")
        else:
            number_text = number_text.replace(",", "").replace(".", "")
    try:
        number = float(number_text)
    except ValueError:
        return None
    multiplier = {"": 1, "k": 1_000, "m": 1_000_000, "b": 1_000_000_000}[suffix]
    return int(round(number * multiplier))


def _safe_datetime(value: Any) -> Optional[datetime]:
    if value is None or value == "":
        return None
    try:
        dt = pd.to_datetime(value, errors="coerce", utc=True)
    except Exception:
        return None
    if pd.isna(dt):
        return None
    if isinstance(dt, pd.Timestamp):
        return dt.to_pydatetime()
    return dt


def parse_relative_time(text: str, reference: Optional[datetime]) -> Optional[datetime]:
    if not reference:
        reference = datetime.now(timezone.utc)
    if reference.tzinfo is None:
        reference = reference.replace(tzinfo=timezone.utc)

    raw = normalize_space(text).lower()
    if not raw:
        return None
    if raw in {"now", "just now"}:
        return reference
    if raw in {"yesterday", "1 day ago"}:
        return reference - timedelta(days=1)

    match = re.fullmatch(r"(\d+)\s*(s|sec|secs|second|seconds|m|min|mins|minute|minutes|h|hr|hrs|hour|hours|d|day|days|w|wk|wks|week|weeks|mo|month|months|y|yr|yrs|year|years)(?:\s+ago)?", raw)
    if not match:
        return None
    amount = int(match.group(1))
    unit = match.group(2)
    if unit in {"s", "sec", "secs", "second", "seconds"}:
        return reference - timedelta(seconds=amount)
    if unit in {"m", "min", "mins", "minute", "minutes"}:
        return reference - timedelta(minutes=amount)
    if unit in {"h", "hr", "hrs", "hour", "hours"}:
        return reference - timedelta(hours=amount)
    if unit in {"d", "day", "days"}:
        return reference - timedelta(days=amount)
    if unit in {"w", "wk", "wks", "week", "weeks"}:
        return reference - timedelta(weeks=amount)
    if unit in {"mo", "month", "months"}:
        return reference - relativedelta(months=amount)
    if unit in {"y", "yr", "yrs", "year", "years"}:
        return reference - relativedelta(years=amount)
    return None


def _instagram_profile_from_href(href: str) -> Optional[str]:
    if not href:
        return None
    parsed = urlparse(href)
    if "instagram.com" not in parsed.netloc.lower():
        return None
    path = parsed.path.strip("/")
    if not path or "/" in path:
        return None
    reserved = {
        "p", "reel", "reels", "explore", "accounts", "direct", "stories",
        "about", "developer", "legal", "web", "challenge",
    }
    if path.lower() in reserved:
        return None
    if not re.fullmatch(r"[A-Za-z0-9._]+", path):
        return None
    return path


def _extract_main_html_from_mhtml(file_bytes: bytes) -> Tuple[str, str, Optional[datetime]]:
    message = BytesParser(policy=policy.default).parsebytes(file_bytes)
    candidates: List[Tuple[int, str, str]] = []
    for part in message.walk():
        if part.get_content_type() != "text/html":
            continue
        payload = part.get_payload(decode=True) or b""
        charset = part.get_content_charset() or "utf-8"
        html = payload.decode(charset, errors="replace")
        location = part.get("Content-Location") or message.get("Snapshot-Content-Location") or ""
        bonus = 10_000_000 if "instagram.com" in location.lower() else 0
        candidates.append((len(payload) + bonus, html, location))

    if not candidates:
        # Some MHTML-like files may be plain HTML.
        html = file_bytes.decode("utf-8", errors="replace")
        return html, "", None

    _, html, location = max(candidates, key=lambda item: item[0])
    capture_dt: Optional[datetime] = None
    raw_date = message.get("Date")
    if raw_date:
        try:
            capture_dt = parsedate_to_datetime(raw_date)
            if capture_dt and capture_dt.tzinfo is None:
                capture_dt = capture_dt.replace(tzinfo=timezone.utc)
        except Exception:
            capture_dt = None
    return html, location, capture_dt


def _post_identity(source_url: str) -> Tuple[str, str]:
    match = re.search(r"instagram\.com/(p|reel|tv)/([^/?#]+)", source_url or "", re.I)
    if not match:
        return "", "Unknown"
    post_type = {"p": "Post", "reel": "Reel", "tv": "IGTV"}.get(match.group(1).lower(), "Post")
    return match.group(2), post_type


def _find_author(card: Tag) -> Tuple[str, str]:
    for anchor in card.find_all("a", href=True):
        username = _instagram_profile_from_href(anchor.get("href", ""))
        label = normalize_space(anchor.get_text(" ", strip=True))
        if username and label and label.lower() == username.lower():
            return username, anchor.get("href", "")
    for anchor in card.find_all("a", href=True):
        username = _instagram_profile_from_href(anchor.get("href", ""))
        if username:
            return username, anchor.get("href", "")
    return "", ""


def _find_comment_text(card: Tag) -> str:
    """
    Extract comment text from both the legacy Instagram comment DOM and the
    newer class-obfuscated DOM saved by Chrome/Edge as MHTML.
    """
    # Legacy Instagram structure.
    body = card.select_one("div._a9zr")
    if body:
        direct_children = [child for child in body.children if isinstance(child, Tag)]
        for child in direct_children:
            if child.name == "h3":
                continue
            classes = set(child.get("class") or [])
            if "xt0psk2" in classes:
                return normalize_space(child.get_text(" ", strip=True))
        for child in direct_children:
            child_text = normalize_space(child.get_text(" ", strip=True))
            if child.name != "h3" and child_text and not re.fullmatch(
                r"(?:\d+[smhdw]|\d+\s+(?:like|likes)|Reply|Comment Options|Like|View replies.*)(?:\s+.*)?",
                child_text,
                re.I,
            ):
                return child_text

    # Modern Instagram structure: author, time, text, then Like/Reply metadata.
    tokens = [normalize_space(token) for token in card.stripped_strings]
    tokens = [token for token in tokens if token]
    if not tokens:
        return ""

    author, _ = _find_author(card)
    time_tag = card.find("time")
    time_text = normalize_space(time_tag.get_text(" ", strip=True)) if time_tag else ""

    start_index = 0
    if time_text:
        for index, token in enumerate(tokens):
            if token == time_text:
                start_index = index + 1
                break
    elif author:
        for index, token in enumerate(tokens):
            lowered = token.lower()
            if lowered == author.lower() or lowered.startswith(author.lower() + " "):
                start_index = index + 1
                break

    metadata_patterns = [
        r"\d[\d.,]*\s*[KMB]?\s+likes?",
        r"Reply",
        r"Like",
        r"Unlike",
        r"Comment Options",
        r"See translation",
        r"View\s+(?:all\s+)?\d*\s*repl(?:y|ies)",
        r"View replies(?:\s*\([^)]+\))?",
        r"Hide replies",
        r"Edited",
    ]

    body_tokens: List[str] = []
    for token in tokens[start_index:]:
        lowered = token.lower()
        if author and (lowered == author.lower() or lowered == f"{author.lower()} verified"):
            continue
        if token == time_text or token == "Verified":
            continue
        if any(re.fullmatch(pattern, token, re.I) for pattern in metadata_patterns):
            break
        body_tokens.append(token)

    text = normalize_space(" ".join(body_tokens))
    if text:
        return text

    ignored = {
        author, "Verified", "Reply", "Comment Options", "Like", "Unlike",
        "View replies", "See translation",
    }
    body_tokens = []
    after_time = not bool(time_text)
    for token in tokens:
        if token in ignored:
            continue
        if time_text and token == time_text:
            after_time = True
            continue
        if not after_time:
            continue
        if re.fullmatch(r"\d[\d,.KMB]*\s+likes?", token, re.I):
            break
        if re.fullmatch(r"View\s+(?:all\s+)?\d*\s*repl(?:y|ies)", token, re.I):
            break
        body_tokens.append(token)
    return normalize_space(" ".join(body_tokens))


def _find_avatar(card: Tag, username: str) -> str:
    for img in card.find_all("img", src=True):
        alt = normalize_space(img.get("alt", "")).lower()
        src = img.get("src", "")
        if username and username.lower() in alt and src.startswith("http"):
            return src
    for img in card.find_all("img", src=True):
        src = img.get("src", "")
        if src.startswith("http"):
            return src
    return ""


def _time_anchored_comment_cards(soup: BeautifulSoup) -> List[Tag]:
    """
    Fallback for newer Instagram HTML where legacy selectors such as _a9zm
    are absent. Each loaded caption/comment still contains a profile link and
    a single <time> element.
    """
    result: List[Tag] = []
    seen_nodes: set[int] = set()

    for time_tag in soup.find_all("time"):
        current: Optional[Tag] = time_tag
        best: Optional[Tag] = None

        for _ in range(18):
            parent = current.parent if current else None
            if not isinstance(parent, Tag):
                break

            time_count = len(parent.find_all("time"))
            if time_count > 1:
                break

            username, _ = _find_author(parent)
            if username and _find_comment_text(parent):
                best = parent

            current = parent

        if best is not None and id(best) not in seen_nodes:
            result.append(best)
            seen_nodes.add(id(best))

    return result


def _unique_comment_cards(soup: BeautifulSoup) -> Tuple[List[Tag], str]:
    selectors = [
        "div._a9zm",
        "ul._a9ym > div",
        "article ul li",
        "[role='dialog'] ul li",
    ]
    result: List[Tag] = []
    seen_nodes: set[int] = set()

    for selector in selectors:
        for node in soup.select(selector):
            if id(node) in seen_nodes or not isinstance(node, Tag):
                continue
            username, _ = _find_author(node)
            has_time = node.find("time") is not None
            if username and has_time and _find_comment_text(node):
                result.append(node)
                seen_nodes.add(id(node))

    specific = [node for node in result if "_a9zm" in (node.get("class") or [])]
    if specific:
        return specific, "Legacy Instagram _a9zm comment cards"
    if result:
        return result, "Instagram list/dialog comment cards"

    modern = _time_anchored_comment_cards(soup)
    if modern:
        return modern, "Modern Instagram time-anchored comment cards"

    return [], "No supported Instagram comment-card structure detected"


def parse_instagram_html(
    html: str,
    source_url: str = "",
    capture_datetime: Optional[datetime] = None,
    source_mode: str = "MHTML Upload",
    source_filename: str = "",
    remove_duplicates: bool = True,
) -> Tuple[pd.DataFrame, Dict[str, Any], Dict[str, Any]]:
    soup = BeautifulSoup(html, "lxml")
    if not source_url:
        canonical = soup.find("link", rel="canonical")
        source_url = canonical.get("href", "") if canonical else ""

    shortcode, post_type = _post_identity(source_url)
    cards, parser_strategy = _unique_comment_cards(soup)

    parsed_cards: List[Dict[str, Any]] = []
    for card_index, card in enumerate(cards):
        username, profile_url = _find_author(card)
        comment_text = _find_comment_text(card)
        time_tag = card.find("time")
        time_text = normalize_space(time_tag.get_text(" ", strip=True)) if time_tag else ""
        exact_datetime = _safe_datetime(time_tag.get("datetime")) if time_tag else None
        date_is_derived = False
        published_at = exact_datetime
        if published_at is None and time_text:
            published_at = parse_relative_time(time_text, capture_datetime)
            date_is_derived = published_at is not None

        card_text = normalize_space(card.get_text(" ", strip=True))
        thread_container = card.find_parent("ul", class_="_a9ym")
        thread_text = normalize_space(thread_container.get_text(" ", strip=True)) if thread_container else card_text
        like_match = re.search(r"(\d[\d.,]*\s*[KMB]?)\s+likes?\b", card_text, re.I)
        like_display = like_match.group(0) if like_match else ""
        like_count = parse_human_count(like_match.group(1)) if like_match else 0

        reply_match = re.search(
            r"View\s+(?:all\s+)?(\d[\d.,]*\s*[KMB]?)\s+repl(?:y|ies)\b",
            thread_text,
            re.I,
        )
        if not reply_match:
            reply_match = re.search(
                r"View\s+(?:all\s+)?repl(?:y|ies)\s*\(?\s*(\d[\d.,]*\s*[KMB]?)\s*\)?",
                thread_text,
                re.I,
            )
        if not reply_match:
            reply_match = re.search(r"View replies\s*\(([^)]+)\)", thread_text, re.I)
        reply_display = reply_match.group(0) if reply_match else ""
        reply_count = parse_human_count(reply_match.group(1)) if reply_match else 0

        comment_url = ""
        if time_tag:
            parent_anchor = time_tag.find_parent("a", href=True)
            if parent_anchor:
                comment_url = parent_anchor.get("href", "")
        if not comment_url:
            for anchor in card.find_all("a", href=True):
                href = anchor.get("href", "")
                if "/c/" in href:
                    comment_url = href
                    break

        id_match = re.search(r"/c/(\d+)/?", comment_url)
        comment_id = id_match.group(1) if id_match else ""
        generated = False
        if not comment_id:
            seed = f"{shortcode}|{username}|{time_text}|{comment_text}|{card_index}"
            comment_id = "generated_" + hashlib.sha1(seed.encode("utf-8", errors="ignore")).hexdigest()[:20]
            generated = True

        is_verified = bool(card.find(attrs={"aria-label": re.compile("verified", re.I)})) or "Verified" in card_text
        avatar_url = _find_avatar(card, username)
        parsed_cards.append(
            {
                "comment_id": comment_id,
                "comment_id_is_generated": generated,
                "parent_comment_id": "",
                "comment_type": "Comment",
                "author_username": username,
                "author_profile_url": profile_url,
                "author_avatar_url": avatar_url,
                "author_is_verified": is_verified,
                "comment_text": comment_text,
                "published_time_text": time_text,
                "published_at": published_at,
                "date_is_derived": date_is_derived,
                "like_count_display": like_display,
                "like_count": int(like_count or 0),
                "reply_count_display": reply_display,
                "reply_count": int(reply_count or 0),
                "word_count": len(comment_text.split()) if comment_text else 0,
                "character_count": len(comment_text),
                "contains_url": bool(re.search(r"https?://|www\.", comment_text, re.I)),
                "hashtag_count": len(re.findall(r"(?<!\w)#[\w.]+", comment_text, re.UNICODE)),
                "mention_count": len(re.findall(r"(?<!\w)@[A-Za-z0-9._]+", comment_text)),
                "comment_url": comment_url,
                "post_shortcode": shortcode,
                "post_url": source_url,
                "source_mode": source_mode,
                "source_filename": source_filename,
                "_card_index": card_index,
            }
        )

    # Identify the post caption card: it is typically the first card, belongs to
    # the post owner, and has no /c/ permalink.
    post_owner = parsed_cards[0]["author_username"] if parsed_cards else ""
    caption_row: Optional[Dict[str, Any]] = None
    comment_rows: List[Dict[str, Any]] = []
    for index, row in enumerate(parsed_cards):
        is_caption = (
            index == 0
            and row["author_username"] == post_owner
            and "/c/" not in row.get("comment_url", "")
        )
        if is_caption:
            caption_row = row
        else:
            row["author_is_post_owner"] = bool(post_owner and row["author_username"] == post_owner)
            comment_rows.append(row)

    before_dedup = len(comment_rows)
    if remove_duplicates and comment_rows:
        seen: set[str] = set()
        deduped: List[Dict[str, Any]] = []
        for row in comment_rows:
            key = row["comment_id"] or hashlib.sha1(
                f"{row['author_username']}|{row['published_time_text']}|{row['comment_text']}".encode("utf-8", errors="ignore")
            ).hexdigest()
            if key in seen:
                continue
            seen.add(key)
            deduped.append(row)
        comment_rows = deduped

    for row_number, row in enumerate(comment_rows, start=1):
        row["row_number"] = row_number
        dt = row.get("published_at")
        if dt:
            row["published_year"] = dt.year
            row["published_month"] = dt.month
            row["published_day"] = dt.day
        else:
            row["published_year"] = None
            row["published_month"] = None
            row["published_day"] = None
        row.pop("_card_index", None)

    df = pd.DataFrame(comment_rows)
    if df.empty:
        df = pd.DataFrame(columns=COMMENT_COLUMNS)
    else:
        for column in COMMENT_COLUMNS:
            if column not in df.columns:
                df[column] = None
        df = df[COMMENT_COLUMNS]
        df["published_at"] = pd.to_datetime(df["published_at"], errors="coerce", utc=True)
        for integer_column in [
            "published_year", "published_month", "published_day", "like_count",
            "reply_count", "word_count", "character_count", "hashtag_count", "mention_count",
        ]:
            df[integer_column] = pd.to_numeric(df[integer_column], errors="coerce").astype("Int64")

    visible_text = soup.get_text(" ", strip=True)
    post_like_count: Optional[int] = None
    post_like_display = ""
    # Prefer a match before the first extracted comment author appears.
    search_text = visible_text
    if comment_rows:
        first_author = comment_rows[0].get("author_username", "")
        if first_author and first_author in visible_text:
            search_text = visible_text.split(first_author, 1)[0]
    post_like_matches = list(re.finditer(r"(\d[\d.,]*\s*[KMB]?)\s+likes\b", search_text, re.I))
    if post_like_matches:
        match = post_like_matches[-1]
        post_like_display = match.group(0)
        post_like_count = parse_human_count(match.group(1))

    title = normalize_space(soup.title.get_text(" ", strip=True)) if soup.title else "Instagram"
    metadata: Dict[str, Any] = {
        "Platform": "Instagram",
        "Page Title": title,
        "Source URL": source_url,
        "Post Type": post_type,
        "Post Shortcode": shortcode,
        "Post Owner": post_owner,
        "Post Caption": caption_row.get("comment_text", "") if caption_row else "",
        "Post Published Time Text": caption_row.get("published_time_text", "") if caption_row else "",
        "Post Published At": caption_row.get("published_at") if caption_row else None,
        "Displayed Post Likes": post_like_display,
        "Post Like Count": post_like_count,
        "Capture Date": capture_datetime,
        "Source Mode": source_mode,
        "Source Filename": source_filename,
        "Parser Version": PARSER_VERSION,
    }

    diagnostics: Dict[str, Any] = {
        "Candidate Cards Detected": len(cards),
        "Caption Cards Excluded": 1 if caption_row else 0,
        "Comments Before Deduplication": before_dedup,
        "Comments Retained": len(df),
        "Duplicates Removed": before_dedup - len(df),
        "Missing Author Username": int(df["author_username"].fillna("").eq("").sum()) if not df.empty else 0,
        "Missing Comment Text": int(df["comment_text"].fillna("").eq("").sum()) if not df.empty else 0,
        "Missing Exact or Derived Date": int(df["published_at"].isna().sum()) if not df.empty else 0,
        "Generated Comment IDs": int(df["comment_id_is_generated"].fillna(False).sum()) if not df.empty else 0,
        "Parser Strategy": parser_strategy,
    }
    return df, metadata, diagnostics


def parse_instagram_mhtml(
    file_bytes: bytes,
    filename: str = "instagram_page.mhtml",
    remove_duplicates: bool = True,
) -> Tuple[pd.DataFrame, Dict[str, Any], Dict[str, Any]]:
    html, source_url, capture_dt = _extract_main_html_from_mhtml(file_bytes)
    return parse_instagram_html(
        html=html,
        source_url=source_url,
        capture_datetime=capture_dt,
        source_mode="MHTML Upload",
        source_filename=filename,
        remove_duplicates=remove_duplicates,
    )


def _click_matching_buttons(page: Any, patterns: Iterable[str], max_clicks: int = 30) -> int:
    clicked = 0
    for pattern in patterns:
        try:
            locator = page.get_by_text(re.compile(pattern, re.I))
            count = min(locator.count(), max_clicks - clicked)
            for index in range(count):
                try:
                    target = locator.nth(index)
                    if target.is_visible():
                        target.click(timeout=1_500)
                        clicked += 1
                        time.sleep(0.35)
                        if clicked >= max_clicks:
                            return clicked
                except Exception:
                    continue
        except Exception:
            continue
    return clicked


def scrape_instagram_url(
    url: str,
    target_comments: int = 100,
    max_scroll_rounds: int = 30,
    wait_seconds: float = 2.0,
    initial_wait_seconds: int = 8,
    headless: bool = True,
    load_replies: bool = False,
    browser_profile_dir: Optional[str] = None,
) -> Tuple[pd.DataFrame, Dict[str, Any], Dict[str, Any]]:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise RuntimeError(
            "Playwright is not installed. Run Install and Run.bat, or install the requirements and Chromium."
        ) from exc

    if not re.search(r"https?://(?:www\.)?instagram\.com/(?:p|reel|tv)/", url, re.I):
        raise ValueError("Enter a valid public Instagram post or reel URL.")

    profile_dir = Path(browser_profile_dir or ".instagram_browser_profile").resolve()
    profile_dir.mkdir(parents=True, exist_ok=True)

    with sync_playwright() as playwright:
        context = playwright.chromium.launch_persistent_context(
            user_data_dir=str(profile_dir),
            headless=headless,
            viewport={"width": 1440, "height": 1000},
            locale="en-US",
            args=["--disable-blink-features=AutomationControlled"],
        )
        page = context.pages[0] if context.pages else context.new_page()
        page.goto(url, wait_until="domcontentloaded", timeout=90_000)
        page.wait_for_timeout(max(1, int(initial_wait_seconds)) * 1_000)

        _click_matching_buttons(
            page,
            [
                r"Allow all cookies",
                r"Only allow essential cookies",
                r"Not now",
                r"View all \d+ comments",
                r"Load more comments",
                r"View more comments",
            ],
            max_clicks=8,
        )

        previous_count = -1
        stable_rounds = 0
        for _ in range(max(1, int(max_scroll_rounds))):
            current_count = page.locator("div._a9zm").count()
            if current_count >= int(target_comments) + 1:
                break

            if load_replies:
                _click_matching_buttons(page, [r"View replies", r"View all \d+ replies"], max_clicks=20)
            _click_matching_buttons(
                page,
                [r"View all \d+ comments", r"Load more comments", r"View more comments"],
                max_clicks=8,
            )

            try:
                page.evaluate(
                    """
                    () => {
                      const candidates = [...document.querySelectorAll('div')]
                        .filter(el => el.scrollHeight > el.clientHeight + 200);
                      const target = candidates.sort((a,b) => b.scrollHeight - a.scrollHeight)[0];
                      if (target) target.scrollTop = target.scrollHeight;
                      window.scrollTo(0, document.body.scrollHeight);
                    }
                    """
                )
            except Exception:
                pass
            page.wait_for_timeout(max(250, int(float(wait_seconds) * 1_000)))

            if current_count == previous_count:
                stable_rounds += 1
            else:
                stable_rounds = 0
            previous_count = current_count
            if stable_rounds >= 5:
                break

        html = page.content()
        final_url = page.url
        context.close()

    df, metadata, diagnostics = parse_instagram_html(
        html=html,
        source_url=final_url or url,
        capture_datetime=datetime.now(timezone.utc),
        source_mode="Live URL Scraping",
        source_filename="",
        remove_duplicates=True,
    )
    if len(df) > int(target_comments):
        df = df.head(int(target_comments)).copy()
        df["row_number"] = range(1, len(df) + 1)
        diagnostics["Comments Retained"] = len(df)
        diagnostics["Target Comments"] = int(target_comments)
    return df, metadata, diagnostics
