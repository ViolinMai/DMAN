import re
from typing import Tuple
from urllib.parse import unquote, urlparse

_NAT_SORT_REGEX = re.compile(r"(\d+)")

# Matches common anime/series episode patterns in strict priority order:
# 1) S01E05, S1E5, E05, EP05, EP.05
_EP_STANDARD_REGEX = re.compile(r"(?:s\d{1,2})?[\s._-]*e(?:p(?:isode)?)?[\s._-]*0*(\d{1,4})(?:v\d+)?(?:\b|[^\w])", re.IGNORECASE)
# 2) [Title] - 05 [Quality] or Title_05.mkv or Title 05.mkv
_EP_DELIMITED_REGEX = re.compile(r"(?:[\s._-]-\s*|\b(?:ep|episode)[\s._-]*)0*(\d{1,4})(?:v\d+)?(?:\b|[^\w])", re.IGNORECASE)
# 3) Standalone numbers flanked by brackets/spaces like [05] or (05)
_EP_BRACKET_REGEX = re.compile(r"[\[\(]0*(\d{1,4})(?:v\d+)?[\]\)]", re.IGNORECASE)

# Strips video resolution, audio channels, codecs, year, and version tags to prevent false positives (e.g. 1080, 264, 265, 720)
_NOISE_CLEANUP_REGEX = re.compile(
    r"\b(?:2160p|1080p|720p|480p|360p|4k|8k|x264|h264|x265|h265|hevc|av1|xvid|10bit|8bit|5\.1|7\.1|2\.0|aac|opus|flac|mp3|dvd|bdrip|web-dl|webrip|v\d+)\b",
    re.IGNORECASE,
)


def extract_episode_or_item_number(name: str, fallback_idx: int) -> int:
    """
    Intelligently extracts true episode number from filenames, ignoring codec numbers
    like H.264, 1080p, AAC2.0, version suffixes like v2, and false positives.
    """
    if not name:
        return fallback_idx

    # Strip extension
    stem = name.rsplit(".", 1)[0] if "." in name else name

    # 1. First priority: Explicit standard SxxExx or Exx / EPxx pattern
    std_match = _EP_STANDARD_REGEX.search(stem)
    if std_match:
        try:
            return int(std_match.group(1))
        except (ValueError, TypeError):
            pass

    # Clean technical video/audio noise
    clean_stem = _NOISE_CLEANUP_REGEX.sub(" ", stem)

    # 2. Second priority: Episode delimited by hyphens or words like ' - 05 '
    del_match = _EP_DELIMITED_REGEX.search(clean_stem)
    if del_match:
        try:
            val = int(del_match.group(1))
            if 0 < val < 2000:
                return val
        except (ValueError, TypeError):
            pass

    # 3. Third priority: Episode in brackets [05]
    bkt_match = _EP_BRACKET_REGEX.search(clean_stem)
    if bkt_match:
        try:
            val = int(bkt_match.group(1))
            if 0 < val < 2000:
                return val
        except (ValueError, TypeError):
            pass

    # 4. Fallback to general numbers in the sanitized string
    raw_nums = re.findall(r"\b0*(\d{1,3})\b", clean_stem)
    for token in reversed(raw_nums):
        try:
            val = int(token)
            if 0 < val < 500:
                return val
        except (ValueError, TypeError):
            pass

    return fallback_idx


def natural_sort_key(text: str) -> Tuple:
    """
    Produces a natural sort key so episodes and numbered files sort logically
    (e.g. Episode 1, Episode 2, Episode 10 instead of 1, 10, 2).
    """
    if not text:
        return ()
    return tuple(
        int(part) if part.isdigit() else part.lower()
        for part in _NAT_SORT_REGEX.split(text)
    )


def extract_domain_from_url(url: str) -> str:
    if not url:
        return ""
    low = url.strip().lower()
    if low.startswith("magnet:?"):
        return "bittorrent.org"
    if low.endswith(".torrent") and not low.startswith(("http://", "https://", "ftp://")):
        return "bittorrent.org"
    try:
        host = (urlparse(low).hostname or "").lower()
        if host.startswith("www."):
            host = host[4:]
        if host.endswith(".debrid.it") or host.endswith(".alldeb.ovh") or "alldebrid." in host:
            return "alldebrid.com"
        # Ignore raw internal S3/CDN server IPs or storage buckets
        if "uploadbay.co" in host or "amazonaws.com" in host or "backblazeb2.com" in host:
            return ""
        # Extract apex root domain for CDNs/subdomains like s3-eu-central-1.uploadbay.co -> uploadbay.co
        parts = host.split(".")
        if len(parts) > 2:
            if parts[-2] in ("co", "com", "net", "org", "gov", "edu"):
                host = ".".join(parts[-3:])
            else:
                host = ".".join(parts[-2:])
        return host
    except Exception:
        return ""


def format_bytes(num_bytes: int) -> str:
    """
    Dynamically scales byte counts to standard B, KB, MB, GB, TB.
    Never outputs oversized numbers like 2000000 KB.
    """
    if num_bytes is None or num_bytes <= 0:
        return "0 B"

    units = ["B", "KB", "MB", "GB", "TB", "PB"]
    size = float(num_bytes)
    unit_idx = 0

    while size >= 1024.0 and unit_idx < len(units) - 1:
        size /= 1024.0
        unit_idx += 1

    if unit_idx == 0:
        return f"{int(size)} B"
    if size >= 100.0:
        return f"{size:.1f} {units[unit_idx]}"
    return f"{size:.2f} {units[unit_idx]}"


def format_speed(bytes_per_sec: int) -> str:
    """
    Formats transfer speed using standard B/s, KB/s, MB/s, GB/s (never mbps).
    """
    if bytes_per_sec is None or bytes_per_sec <= 0:
        return "0 B/s"
    return f"{format_bytes(bytes_per_sec)}/s"


def format_eta(total_bytes: int, completed_bytes: int, speed_bps: int) -> str:
    if speed_bps <= 0 or total_bytes <= 0 or completed_bytes >= total_bytes:
        return "~"
    remaining_seconds = int((total_bytes - completed_bytes) / speed_bps)
    if remaining_seconds < 60:
        return f"{remaining_seconds}s"
    minutes, seconds = divmod(remaining_seconds, 60)
    if minutes < 60:
        return f"{minutes}m {seconds:02d}s"
    hours, minutes = divmod(minutes, 60)
    if hours < 24:
        return f"{hours}h {minutes:02d}m"
    days, hours = divmod(hours, 24)
    return f"{days}d {hours}h"


def is_metadata_only_task(item: dict) -> bool:
    """
    Detects whether an aria2 item is a temporary BitTorrent [METADATA] fetch task.
    """
    files = item.get("files", [])
    if files:
        path = files[0].get("path", "")
        if path.startswith("[METADATA]"):
            return True
    if item.get("followedBy"):
        return True
    return False


def resolve_package_name(save_dir: str) -> str:
    """
    Derives the parent package group name from the target folder name,
    falling back to 'Various Files' if root or empty.
    """
    if not save_dir:
        return "Various Files"
    normalized = save_dir.replace("\\", "/").rstrip("/")
    if not normalized:
        return "Various Files"
    parts = [p for p in normalized.split("/") if p and not p.endswith(":")]
    if not parts:
        return "Various Files"
    folder = parts[-1].strip()
    return folder if folder else "Various Files"


def resolve_primary_file_path(item: dict) -> str:
    files = item.get("files", [])
    if files:
        p = files[0].get("path", "")
        if p and not p.startswith("[METADATA]"):
            return p
    return ""


def resolve_source_uri(item: dict) -> str:
    files = item.get("files", [])
    if files:
        uris = files[0].get("uris", [])
        if uris and uris[0].get("uri"):
            return uris[0]["uri"]
    info_hash = item.get("infoHash", "")
    if info_hash:
        return f"magnet:?xt=urn:btih:{info_hash}"
    return ""


def resolve_display_name(item: dict) -> str:
    bt_info = item.get("bittorrent", {}).get("info", {})
    if bt_info.get("name"):
        return bt_info["name"]

    files = item.get("files", [])
    if files:
        first_file = files[0]
        file_path = first_file.get("path", "")
        if file_path:
            if file_path.startswith("[METADATA]"):
                clean_meta = file_path.replace("[METADATA]", "").strip()
                return f"Fetching Metadata: {clean_meta}" if clean_meta else "Fetching Magnet Metadata..."
            normalized = file_path.replace("\\", "/")
            basename = normalized.split("/")[-1].strip()
            if basename:
                return basename

        uris = first_file.get("uris", [])
        if uris:
            raw_uri = uris[0].get("uri", "")
            if raw_uri:
                parsed = urlparse(raw_uri)
                url_name = unquote(parsed.path.split("/")[-1]).strip()
                if url_name:
                    return url_name
                return raw_uri

    if "bittorrent" in item:
        return "Fetching Magnet Metadata..."

    return f"Task #{item.get('gid', 'unknown')}"
