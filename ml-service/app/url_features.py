import ipaddress
import re
from urllib.parse import SplitResult, urlsplit


URL_FEATURE_NAMES = [
    "url_length",
    "special_char_count",
    "has_https",
    "has_ip_address",
    "suspicious_keyword_count",
    "domain_length",
    "domain_has_punycode",
    "has_nonstandard_port",
]

PICKLE_URL_FEATURE_NAMES = [
    "@",
    "?",
    "-",
    "=",
    ".",
    "#",
    "%",
    "+",
    "$",
    "!",
    "*",
    ",",
    "//",
    "abnormal_url",
    "httpSecure",
    "digits",
    "special_chars",
    "letter_count",
    "url_shortend",
    "have_ip",
]

SUSPICIOUS_KEYWORDS = (
    "account",
    "banking",
    "confirm",
    "login",
    "password",
    "payment",
    "secure",
    "signin",
    "update",
    "verify",
    "wallet",
)

URL_SHORTENER_DOMAINS = {
    "adf.ly",
    "bit.do",
    "bit.ly",
    "buff.ly",
    "cutt.ly",
    "goo.gl",
    "is.gd",
    "lnkd.in",
    "ow.ly",
    "rb.gy",
    "t.co",
    "tiny.cc",
    "tinyurl.com",
    "v.gd",
    "x.co",
}


def _parse_url(url: str) -> tuple[str, SplitResult, str, int | None]:
    value = url.strip()
    if not value:
        raise ValueError("URL must not be blank")

    parsed_input = (
        value
        if value.startswith("//") or re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", value)
        else f"//{value}"
    )
    try:
        parsed = urlsplit(parsed_input)
        hostname = (parsed.hostname or "").rstrip(".").lower()
        port = parsed.port
    except ValueError as error:
        raise ValueError("URL is malformed") from error

    if not hostname or any(character.isspace() for character in hostname):
        raise ValueError("URL must include a hostname")

    return value, parsed, hostname, port


def extract_url_hostname(url: str) -> str:
    return _parse_url(url)[2]


def has_strong_url_indicators(features: dict[str, int]) -> bool:
    keyword_support = features["suspicious_keyword_count"] >= 2 or (
        features["suspicious_keyword_count"] >= 1
        and (
            not features["has_https"]
            or features["url_length"] >= 100
            or features["domain_digit_count"] >= 2
            or features["domain_hyphen_count"] >= 2
        )
    )
    structural_support = (
        features["subdomain_count"] >= 4
        or features["domain_digit_count"] >= 3
        or (
            features["domain_hyphen_count"] >= 3
            and features["domain_digit_count"] >= 1
        )
        or (
            features["url_length"] >= 150
            and features["special_char_count"] >= 20
        )
    )
    return bool(
        features["has_ip_address"]
        or features["domain_has_punycode"]
        or features["has_nonstandard_port"]
        or keyword_support
        or structural_support
    )


def classify_url(
    phishing_probability: float,
    has_strong_indicators: bool,
    confidence_threshold: float,
) -> str:
    if phishing_probability >= confidence_threshold and has_strong_indicators:
        return "PHISHING"
    if phishing_probability <= 1 - confidence_threshold and not has_strong_indicators:
        return "LEGITIMATE"
    return "UNKNOWN"


def extract_url_features(url: str) -> dict[str, int]:
    value, parsed, hostname, port = _parse_url(url)
    labels = [label for label in hostname.split(".") if label]
    try:
        ipaddress.ip_address(hostname)
        has_ip_address = 1
    except ValueError:
        has_ip_address = 0

    lowered_url = value.lower()
    suspicious_keyword_count = sum(keyword in lowered_url for keyword in SUSPICIOUS_KEYWORDS)
    standard_ports = {None, 80, 443}

    return {
        "url_length": len(value),
        "special_char_count": sum(not character.isalnum() for character in value),
        "subdomain_count": 0 if has_ip_address else max(0, len(labels) - 2),
        "has_https": int(parsed.scheme.lower() == "https"),
        "has_ip_address": has_ip_address,
        "suspicious_keyword_count": suspicious_keyword_count,
        "domain_length": len(hostname),
        "domain_digit_count": sum(character.isdigit() for character in hostname),
        "domain_hyphen_count": hostname.count("-"),
        "domain_dot_count": hostname.count("."),
        "domain_has_punycode": int("xn--" in hostname),
        "has_nonstandard_port": int(port not in standard_ports),
    }


def extract_pickle_url_features(url: str) -> dict[str, int]:
    value, parsed, hostname, _ = _parse_url(url)
    lowered_hostname = hostname.lower()
    existing_features = extract_url_features(url)
    try:
        ipaddress.ip_address(hostname)
        has_ip_address = 1
    except ValueError:
        has_ip_address = 0

    features = {
        character: value.count(character)
        for character in ("@", "?", "-", "=", ".", "#", "%", "+", "$", "!", "*", ",", "//")
    }
    features.update(
        {
            "abnormal_url": int(has_strong_url_indicators(existing_features)),
            "httpSecure": int(parsed.scheme.lower() == "https"),
            "digits": sum(character.isdigit() for character in value),
            "special_chars": sum(not character.isalnum() for character in value),
            "letter_count": sum(character.isalpha() for character in value),
            "url_shortend": int(
                any(
                    lowered_hostname == domain or lowered_hostname.endswith(f".{domain}")
                    for domain in URL_SHORTENER_DOMAINS
                )
            ),
            "have_ip": has_ip_address,
        }
    )
    return features


def get_url_indicators(url: str, features: dict[str, int]) -> list[str]:
    indicators = []
    if features["has_ip_address"]:
        indicators.append("URL uses an IP address instead of a domain name")
    if not features["has_https"]:
        indicators.append("URL does not specify HTTPS")
    if features["subdomain_count"] >= 3:
        indicators.append("URL contains multiple subdomains")
    if features["suspicious_keyword_count"]:
        indicators.append("URL contains suspicious account or payment-related keywords")
    if features["domain_has_punycode"]:
        indicators.append("Domain uses punycode encoding")
    if "@" in url:
        indicators.append("URL contains an @ symbol")
    return indicators
