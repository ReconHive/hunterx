"""
Detection rules. Group 1 (when present) is the sensitive value.
"""

from __future__ import annotations

import re


def _rule(severity: str, name: str, pattern: str, flags: int = 0):

    return severity, name, re.compile(pattern, flags)


# Provider-specific formats: very few false positives.
SECRETS = [
    _rule("CRITICAL", "Private key",
          r"(-----BEGIN (?:RSA |EC |DSA |OPENSSH |ENCRYPTED |PGP )?PRIVATE KEY(?: BLOCK)?-----"
          r"(?:\\r|\\n|\\/|[\s\"'+,])*[A-Za-z0-9+/]{40,})"),
    _rule("CRITICAL", "AWS secret access key",
          r"aws.{0,20}?secret.{0,20}?[\"'`]([A-Za-z0-9/+=]{40})[\"'`]", re.I),
    _rule("CRITICAL", "Stripe secret key", r"\b((?:sk|rk)_live_[A-Za-z0-9]{20,})"),
    _rule("CRITICAL", "GitHub token",
          r"\b(gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{60,})"),
    _rule("CRITICAL", "GitLab token", r"\b(glpat-[A-Za-z0-9_\-]{20,})"),
    _rule("CRITICAL", "Anthropic API key", r"\b(sk-ant-[A-Za-z0-9_\-]{32,})"),
    _rule("CRITICAL", "OpenAI API key",
          r"\b(sk-(?:proj-|svcacct-)[A-Za-z0-9_\-]{40,}|sk-[A-Za-z0-9]{48})\b"),
    _rule("CRITICAL", "SendGrid key", r"\b(SG\.[A-Za-z0-9_\-]{22}\.[A-Za-z0-9_\-]{43})"),
    _rule("CRITICAL", "Database URL with password",
          r"\b((?:mongodb(?:\+srv)?|postgres(?:ql)?|mysql|rediss?|amqps?)://"
          r"[^\s\"'`:@/]{0,64}:[^\s\"'`@/]{3,128}@[^\s\"'`]{3,200})"),
    _rule("CRITICAL", "GCP service account",
          r"(\"type\"\s*:\s*\"service_account\")"),
    _rule("HIGH", "AWS access key ID", r"\b((?:AKIA|ASIA)[0-9A-Z]{16})\b"),
    _rule("HIGH", "Slack token", r"\b(xox[baprs]-\d{6,}-[A-Za-z0-9-]{10,})"),
    _rule("HIGH", "Slack webhook",
          r"(https://hooks\.slack\.com/services/T[A-Z0-9]+/B[A-Z0-9]+/[A-Za-z0-9]{20,})"),
    _rule("HIGH", "Discord webhook",
          r"(https://discord(?:app)?\.com/api/webhooks/\d{15,}/[A-Za-z0-9_\-]{50,})"),
    _rule("HIGH", "Telegram bot token", r"\b(\d{8,10}:AA[A-Za-z0-9_\-]{33})\b"),
    _rule("HIGH", "Mailgun key", r"\b(key-[0-9a-f]{32})\b"),
    _rule("HIGH", "Twilio API key", r"\b(SK[0-9a-f]{32})\b"),
    _rule("HIGH", "Shopify token", r"\b(shp(?:at|ca|pa|ss)_[0-9a-fA-F]{32})\b"),
    _rule("HIGH", "npm token", r"\b(npm_[A-Za-z0-9]{36})\b"),
    _rule("HIGH", "Credentials in URL",
          r"\b(https?://[A-Za-z0-9._%+\-]{2,64}:[^\s\"'`@/${}]{3,64}@[A-Za-z0-9.\-]+\.[A-Za-z]{2,})"),
    _rule("MEDIUM", "JWT",
          r"\b(eyJ[A-Za-z0-9_\-]{10,}\.eyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,})"),
    _rule("MEDIUM", "Bearer token", r"Bearer\s+([A-Za-z0-9._\-]{24,})"),
    _rule("LOW", "Google API key (check restrictions)", r"\b(AIza[0-9A-Za-z_\-]{35})"),
    _rule("INFO", "Google OAuth client ID",
          r"\b(\d{10,13}-[a-z0-9]{32}\.apps\.googleusercontent\.com)"),
    _rule("INFO", "Stripe publishable key", r"\b(pk_live_[A-Za-z0-9]{24,})"),
]

# name = "value" assignments; filtered by entropy and placeholders.
GENERIC = re.compile(
    r"(?:password|passwd|client[_\-]?secret|secret[_\-]?key|api[_\-]?secret|api[_\-]?key|"
    r"access[_\-]?token|auth[_\-]?token|private[_\-]?token)"
    r"[\"']?\s*[:=]\s*[\"'`]([^\"'`\s]{8,120})[\"'`]",
    re.I,
)

LEAKS = [
    _rule("LOW", "Email address",
          r"[\"'`:>\s]([A-Za-z0-9._%+\-]{2,40}@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)*\.[A-Za-z]{2,10})\b"),
    _rule("LOW", "Internal IP address",
          r"(?<![\d.])((?:10\.(?:\d{1,3}\.){2}|192\.168\.\d{1,3}\.|172\.(?:1[6-9]|2\d|3[01])\.\d{1,3}\.)\d{1,3})(?![\d.])"),
    _rule("LOW", "Internal hostname",
          r"https?://([A-Za-z0-9\-.]+\.(?:internal|local|corp|lan|intra))\b"),
    _rule("LOW", "S3 bucket",
          r"\b([a-z0-9.\-]{3,63}\.s3(?:[.\-][a-z0-9\-]+)?\.amazonaws\.com|s3(?:[.\-][a-z0-9\-]+)?\.amazonaws\.com/[a-z0-9.\-]{3,63})"),
    _rule("LOW", "Google Cloud bucket", r"\b(storage\.googleapis\.com/[a-z0-9._\-]{3,63})"),
    _rule("LOW", "Azure blob storage", r"\b([a-z0-9]{3,24}\.blob\.core\.windows\.net)"),
    _rule("LOW", "Firebase database", r"\b([a-z0-9\-]+\.(?:firebaseio\.com|firebasedatabase\.app))"),
]

PLACEHOLDER = re.compile(
    r"example|your[_\-]|x{5,}|\*{3,}|changeme|placeholder|dummy|redacted|\$\{|\{\{|<[a-z]",
    re.I,
)

# Quoted strings that look like paths or URLs.
PATH = re.compile(
    r"[\"'`]((?:/|\.{1,2}/|api/|rest/|graphql|v\d/)[A-Za-z0-9_\-./{}$:]{1,200}(?:\?[^\"'`\s<>]{0,200})?)[\"'`]"
)

URL = re.compile(r"\b((?:https?|wss?)://[A-Za-z0-9.\-]+(?::\d+)?(?:/[^\s\"'`<>\\)]*)?)")

CALL = re.compile(r"\.(get|post|put|delete|patch)\(\s*[\"'`]([^\"'`\s]{2,200})[\"'`]")

FETCH = re.compile(
    r"fetch\(\s*[\"'`]([^\"'`\s]{2,200})[\"'`](?:\s*,\s*\{[^{}]{0,200}?method\s*:\s*[\"'`](\w+))?"
)

XHR = re.compile(r"\.open\(\s*[\"'`](GET|POST|PUT|DELETE|PATCH)[\"'`]\s*,\s*[\"'`]([^\"'`\s]{2,200})")

JS_REF = re.compile(r"[\"'`]([A-Za-z0-9_\-./~]{1,150}\.m?js(?:\?[A-Za-z0-9_\-.=&]{0,60})?)[\"'`]")

SOURCE_MAP = re.compile(r"//[#@]\s*sourceMappingURL=(\S+)")

STATIC = re.compile(
    r"\.(?:png|jpe?g|gif|svg|webp|ico|css|scss|woff2?|ttf|eot|mp4|mp3|m?js|map|html?)(?:\?|$)",
    re.I,
)

INTERESTING = re.compile(
    r"admin|internal|private|debug|graphql|swagger|api-docs|openapi|actuator|upload|token|auth|"
    r"login|password|reset|user|account|payment|config|backup|export|\.env|\.git",
    re.I,
)

NOISE_HOSTS = (
    "w3.org", "schema.org", "reactjs.org", "react.dev", "mozilla.org", "github.com",
    "npmjs.com", "stackoverflow.com", "jquery.com", "vuejs.org", "angular.io",
    "momentjs.com", "lodash.com", "example.com", "localhost",
)

NOISE_PATH = re.compile(r"^\.{1,2}/[^.?]*$|\.$|^/(?:ogg|mp4|webm|mpeg|png|plain)$")

LIBRARY = re.compile(
    r"/(?:jquery|bootstrap|popper|swiper|flickity|rbtools|rs6|gsap|lodash|moment|wow|"
    r"lightgallery|isotope)(?:[.\-][\w.\-]*)?\.js|/vendors?/",
    re.I,
)
