"""
What can be configured: provider types and platform settings.

The admin panel builds its forms from this catalog and the API validates
against it, so a new option only has to be described here.
"""

from __future__ import annotations

import re
import zoneinfo
from typing import Any, Dict, List, Optional, Tuple

from platform_config import legal
from platform_config.places import COUNTRIES, check_gstin

Field = Dict[str, Any]


def _field(key: str, label: str, kind: str = "text", **options: Any) -> Field:
    """
    kind: text, longtext, url, email, secret, integer, number, boolean, select, model
    options: required, default, help, min, max, choices, and ``destination`` for
    fields that decide where the provider's secrets are sent.
    """
    return {"key": key, "label": label, "kind": kind, "required": False, "default": None, "help": "", **options}


_AI_LIMITS = [
    _field("max_output_tokens", "Longest reply (tokens)", "integer", default=16000, min=1000, max=200000,
           required=True, help="Must be enough for a whole file. Models that think first need more."),
    _field("timeout_seconds", "Give up after (seconds)", "integer", default=900, min=30, max=3600, required=True),
    _field("input_price", "Price per million input tokens (USD)", "number", default=0, min=0, required=True,
           help="Used to record what each build costs you."),
    _field("output_price", "Price per million output tokens (USD)", "number", default=0, min=0, required=True),
]

_WEBHOOK_HELP = (
    "Optional, but makes payments show up at once instead of within minutes. "
    "Save first, then create a webhook at the provider for the address shown on this page."
)

PROVIDER_KINDS: Dict[str, Dict[str, Any]] = {
    "ai": {
        "label": "AI models",
        "help": "Write the apps. The first enabled provider is used; the next ones take over if it fails.",
        "types": {
            "openai_compatible": {
                "label": "OpenAI-compatible API",
                "help": "Works with OpenAI and the many services and local servers that offer the same API.",
                "presets": [
                    {"label": "OpenAI", "values": {"base_url": "https://api.openai.com/v1"}},
                    {"label": "Google Gemini", "values": {"base_url": "https://generativelanguage.googleapis.com/v1beta/openai"}},
                    {"label": "OpenRouter", "values": {"base_url": "https://openrouter.ai/api/v1"}},
                    {"label": "Groq", "values": {"base_url": "https://api.groq.com/openai/v1"}},
                    {"label": "DeepSeek", "values": {"base_url": "https://api.deepseek.com/v1"}},
                    {"label": "Mistral", "values": {"base_url": "https://api.mistral.ai/v1"}},
                    {"label": "Together AI", "values": {"base_url": "https://api.together.xyz/v1"}},
                ],
                "fields": [
                    _field("base_url", "API address", "url", required=True, destination=True,
                           help="Usually ends in /v1."),
                    _field("api_key", "API key", "secret", help="Leave empty for a local server without one."),
                    _field("model", "Model", "model", required=True),
                    *_AI_LIMITS,
                ],
            },
            "anthropic": {
                "label": "Anthropic (Claude)",
                "help": "",
                "presets": [],
                "fields": [
                    _field("api_key", "API key", "secret", required=True),
                    _field("model", "Model", "model", required=True),
                    _field("base_url", "API address", "url", required=True, destination=True,
                           default="https://api.anthropic.com"),
                    _field("api_version", "API version", required=True, default="2026-10-21"),
                    *_AI_LIMITS,
                ],
            },
            "ollama": {
                "label": "Ollama (your own computer or server)",
                "help": "",
                "presets": [],
                "fields": [
                    _field("base_url", "Ollama address", "url", required=True, destination=True,
                           default="http://host.docker.internal:11434",
                           help="host.docker.internal is the computer that runs Docker."),
                    _field("model", "Model", "model", required=True),
                    _field("context_tokens", "Context size (tokens)", "integer", default=32768, min=8192,
                           max=1000000, required=True),
                    *_AI_LIMITS,
                ],
            },
        },
    },
    "payment": {
        "label": "Payments",
        "help": "How customers pay for a plan. They choose between all enabled providers.",
        "types": {
            "stripe": {
                "label": "Stripe",
                "help": "Cards and local payment methods in most countries. Customers pay on Stripe's own page.",
                "presets": [],
                "fields": [
                    _field("secret_key", "Secret key", "secret", required=True,
                           help="Starts with sk_live_, or sk_test_ to try it without real money."),
                    _field("webhook_secret", "Webhook signing secret", "secret", help=_WEBHOOK_HELP + (
                        " Events: checkout.session.completed, invoice.paid, invoice.payment_failed, "
                        "customer.subscription.updated and customer.subscription.deleted.")),
                    _field("base_url", "API address", "url", required=True, destination=True,
                           default="https://api.stripe.com"),
                    _field("api_version", "API version", required=True, default="2026-12-16.endive"),
                ],
            },
            "razorpay": {
                "label": "Razorpay",
                "help": "Cards and UPI in India. Subscriptions must be enabled in your Razorpay account. "
                        "Customers pay on Razorpay's own page.",
                "presets": [],
                "fields": [
                    _field("key_id", "Key ID", required=True, destination=True,
                           help="Starts with rzp_live_, or rzp_test_ to try it without real money."),
                    _field("key_secret", "Key secret", "secret", required=True),
                    _field("webhook_secret", "Webhook secret", "secret",
                           help=_WEBHOOK_HELP + " Events: all that start with subscription."),
                    _field("total_count", "Stop after this many monthly payments", "integer", default=120, min=1,
                           max=1200, required=True, help="Razorpay needs an end; the customer can then subscribe again."),
                    _field("base_url", "API address", "url", required=True, destination=True,
                           default="https://api.razorpay.com"),
                ],
            },
            "manual": {
                "label": "Any other way (bank transfer, UPI, PayPal, payment link...)",
                "help": "Customers see your instructions. You confirm each payment under Admin, Payments.",
                "presets": [],
                "fields": [
                    _field("instructions", "Payment instructions", "longtext", required=True,
                           help="For example your bank details. Customers are asked to quote a reference."),
                    _field("payment_link", "Payment link", "url",
                           help="A page of any payment service where customers can pay."),
                ],
            },
        },
    },
    "email": {
        "label": "Email",
        "help": "Sends password reset links. The first enabled provider is used; the next ones take over if it fails.",
        "types": {
            "smtp": {
                "label": "SMTP",
                "help": "Every email service offers SMTP details in its settings.",
                "presets": [
                    {"label": "SendGrid", "values": {"host": "smtp.sendgrid.net", "username": "apikey"}},
                    {"label": "Resend", "values": {"host": "smtp.resend.com", "username": "resend"}},
                    {"label": "Gmail / Google Workspace", "values": {"host": "smtp.gmail.com"}},
                ],
                "fields": [
                    _field("host", "Server", required=True, destination=True),
                    _field("port", "Port", "integer", default=587, min=1, max=65535, required=True, destination=True),
                    _field("security", "Encryption", "select", default="starttls", required=True, destination=True,
                           choices=[{"value": "starttls", "label": "STARTTLS (usually port 587)"},
                                    {"value": "ssl", "label": "SSL/TLS (usually port 465)"},
                                    {"value": "none", "label": "None (local testing only)"}]),
                    _field("username", "Username"),
                    _field("password", "Password or API key", "secret"),
                    _field("from_address", "Send from", "email", required=True,
                           help="Must be an address your email service lets you use."),
                ],
            },
        },
    },
    "signin": {
        "label": "Sign-in",
        "help": "Adds a button to the login and signup pages for each enabled provider.",
        "types": {
            "oidc": {
                "label": "OpenID Connect (Google, Okta, Auth0, Keycloak...)",
                "help": "Works with any service that supports the OpenID Connect standard.",
                "presets": [{"label": "Google", "values": {"issuer": "https://accounts.google.com"}}],
                "fields": [
                    _field("issuer", "Issuer address", "url", required=True, destination=True),
                    _field("client_id", "Client ID", required=True),
                    _field("client_secret", "Client secret", "secret", required=True),
                    _field("scopes", "Scopes", required=True, default="openid email profile"),
                    _field("trust_email", "Accept addresses not marked as verified", "boolean", default=False,
                           help="Only for your own company directory. With a public service, this would let "
                                "people take over accounts by claiming someone else's address."),
                ],
            },
            "github": {
                "label": "GitHub",
                "help": "",
                "presets": [],
                "fields": [
                    _field("client_id", "Client ID", required=True),
                    _field("client_secret", "Client secret", "secret", required=True),
                    _field("web_url", "GitHub address", "url", required=True, destination=True,
                           default="https://github.com", help="Change only for GitHub Enterprise Server."),
                    _field("api_url", "GitHub API address", "url", required=True, destination=True,
                           default="https://api.github.com"),
                ],
            },
        },
    },
    "backup": {
        "label": "Backup storage",
        "help": "Keeps a copy of every backup away from this server, so that losing the server does not lose your "
                "data. Every enabled one gets a copy. Files are encrypted before they are sent.",
        "types": {
            "s3": {
                "label": "S3-compatible storage",
                "help": "Works with Amazon S3, Cloudflare R2, Backblaze B2, DigitalOcean Spaces, MinIO and others. "
                        "Create a private bucket and an access key that can only use that bucket.",
                "presets": [
                    {"label": "Amazon S3", "values": {"endpoint": "https://s3.us-east-1.amazonaws.com", "region": "us-east-1"}},
                    {"label": "Cloudflare R2", "values": {"endpoint": "https://ACCOUNT_ID.r2.cloudflarestorage.com", "region": "auto"}},
                    {"label": "Backblaze B2", "values": {"endpoint": "https://s3.us-west-004.backblazeb2.com", "region": "us-west-004"}},
                ],
                "fields": [
                    _field("endpoint", "Storage address", "url", required=True, destination=True,
                           help="Without the bucket name."),
                    _field("region", "Region", required=True, default="us-east-1"),
                    _field("bucket", "Bucket", required=True, destination=True),
                    _field("folder", "Folder in the bucket",
                           help="Use a different folder for each website: old backups in it are deleted."),
                    _field("access_key_id", "Access key ID", required=True),
                    _field("secret_access_key", "Secret access key", "secret", required=True),
                ],
            },
        },
    },
}

SETTING_GROUPS: List[Dict[str, Any]] = [
    {
        "label": "Website",
        "fields": [
            _field("site_name", "Name", required=True, default="Software Factory"),
            _field("headline", "Headline on the home page", required=True, default="Describe your app. Get working code."),
            _field("tagline", "Text under the headline", "longtext", required=True,
                   default="Say what your app should do. AI plans it, writes it, and test-runs it, "
                           "then you download a complete project."),
            _field("public_url", "Address of this website", "url",
                   help="Used for links in emails and for sign-in providers, for example https://example.com"),
            _field("support_email", "Support email", "email", help="Shown to customers who need help or another plan."),
        ],
    },
    {
        "label": "Legal pages",
        "fields": [
            _field("legal_published", "Show the terms, privacy and refund pages", "boolean", default=False,
                   help="The texts below are drafts. Have a lawyer check them for your business before you turn this "
                        "on. In the texts, a line starting with ## is a heading and - is a list item."),
            _field("business_name", "Legal name of your business"),
            _field("business_address", "Business address"),
            _field("governing_law", "Country or state whose law applies"),
            _field("terms_text", "Terms of service", "longtext", required=True, default=legal.TERMS),
            _field("privacy_text", "Privacy policy", "longtext", required=True, default=legal.PRIVACY),
            _field("refund_text", "Refund policy", "longtext", required=True, default=legal.REFUNDS),
        ],
    },
    {
        "label": "Accounts",
        "fields": [
            _field("signup_enabled", "New people can sign up", "boolean", default=True),
            _field("confirm_email", "New customers must confirm their email address", "boolean", default=True,
                   help="They can't build or pay before entering a code we email them. Needs an email provider; "
                        "until there is one, nobody is asked."),
            _field("password_min_length", "Shortest password", "integer", default=12, min=8, max=64, required=True),
            _field("lockout_attempts", "Wrong passwords before an account locks", "integer", default=5, min=3, max=50, required=True),
            _field("lockout_minutes", "Minutes an account stays locked", "integer", default=15, min=1, max=1440, required=True),
            _field("max_organizations", "Organizations one person can own", "integer", default=3, min=1, max=1000,
                   required=True, help="Each organization gets its own monthly builds."),
        ],
    },
    {
        "label": "Builds",
        "fields": [
            _field("build_instructions", "Extra instructions for the AI", "longtext",
                   help="Added to every build, for example a visual style or a language to use."),
            _field("max_repair_rounds", "Attempts to fix an app that fails its checks", "integer", default=3, min=0, max=10, required=True),
        ],
    },
    {
        "label": "Payments",
        "fields": [
            _field("payment_grace_days", "Days to wait for a late manual payment", "integer", default=3, min=0, max=60,
                   required=True, help="Then the customer goes back to the starting plan. Stripe and Razorpay use the "
                                       "retry rules of your account there."),
            _field("email_manual_orders", "Email administrators about new manual orders", "boolean", default=True,
                   help="Sent when a customer chooses a payment you confirm yourself, such as a bank transfer. "
                        "Needs an email provider."),
            _field("email_payments", "Email customers when their payment is confirmed", "boolean", default=True,
                   help="Says until when their plan is active, and links to the invoice if there is one. Sent for "
                        "the first payment and for every renewal. Needs an email provider."),
        ],
    },
    {
        "label": "Tax and invoices",
        "fields": [
            _field("tax_enabled", "Charge tax and issue invoices", "boolean", default=False,
                   help="Applies to new subscriptions. Set the rates under Admin, Tax. Your business name and address "
                        "are under Legal pages. Ask an accountant what applies to you."),
            _field("tax_prices", "The prices of your plans", "select", default="included", required=True,
                   choices=[{"value": "included", "label": "include tax"},
                            {"value": "added", "label": "do not include tax: it is added at checkout"}]),
            _field("business_country", "Country of your business", "select",
                   choices=[{"value": code, "label": name} for code, name in COUNTRIES.items()]),
            _field("tax_number", "Your tax number", help="For example your GSTIN or VAT number. Printed on invoices."),
            _field("tax_service_code", "Service code", help="Printed on invoices. In India, the SAC of your service."),
            _field("invoice_prefix", "Invoice numbers start with", default="INV", required=True,
                   help="Up to 4 letters or digits. Numbers look like INV/2027/0001."),
            _field("invoice_year_start", "First month of your financial year (1 to 12)", "integer", default=1, min=1,
                   max=12, required=True, help="Invoice numbers start again each year. In India this is 4, for April."),
            _field("business_timezone", "Time zone of your business", default="UTC", required=True,
                   help="Decides the date on invoices, for example Asia/Kolkata."),
            _field("invoice_footer", "Text at the bottom of invoices", "longtext"),
        ],
    },
    {
        "label": "Backups",
        "fields": [
            _field("backup_hour", "Hour of the daily backup (0 to 23, UTC)", "integer", default=2, min=0, max=23, required=True),
            _field("backup_keep_days", "Days to keep backups", "integer", default=14, min=1, max=3650, required=True,
                   help="The newest backup is always kept."),
        ],
    },
    {
        "label": "Limits",
        "fields": [
            _field("requests_per_minute", "Requests per person per minute", "integer", default=240, min=60, max=100000, required=True),
            _field("build_starts_per_minute", "New projects and builds per person per minute", "integer", default=6, min=1, max=1000, required=True),
        ],
    },
]

SETTINGS: Dict[str, Field] = {f["key"]: f for group in SETTING_GROUPS for f in group["fields"]}
SETTING_DEFAULTS: Dict[str, Any] = {key: f["default"] for key, f in SETTINGS.items()}


def check_settings(values: Dict[str, Any]) -> None:
    """Rules that involve several settings. Raises ValueError."""
    if values["legal_published"]:
        needed = ("business_name", "business_address", "governing_law", "support_email")
        missing = [SETTINGS[key]["label"] for key in needed if not values[key]]
        if missing:
            raise ValueError(f"Before showing the legal pages, fill in: {', '.join(missing)}")
    if values["tax_enabled"]:
        needed = ("business_name", "business_address", "business_country", "tax_number")
        missing = [SETTINGS[key]["label"] for key in needed if not values[key]]
        if missing:
            raise ValueError(f"Before charging tax, fill in: {', '.join(missing)}")
        if values["business_country"] == "IN":
            check_gstin(values["tax_number"])
    if not re.fullmatch(r"[A-Za-z0-9]{1,4}", values["invoice_prefix"]):
        raise ValueError("Invoice numbers must start with 1 to 4 letters or digits")
    try:
        zoneinfo.ZoneInfo(values["business_timezone"])
    except (ValueError, OSError, zoneinfo.ZoneInfoNotFoundError):
        raise ValueError("The time zone must be a name such as Asia/Kolkata or Europe/London") from None


def provider_fields(kind: str, type_: str) -> List[Field]:
    """Fields of a provider type. Raises ValueError if there is no such type."""
    try:
        return PROVIDER_KINDS[kind]["types"][type_]["fields"]
    except KeyError:
        raise ValueError(f"Unknown provider type: {kind}/{type_}") from None


def clean_value(field: Field, value: Any) -> Any:
    """Validate one submitted value. Raises ValueError with a message for the form."""
    label, kind = field["label"], field["kind"]
    if isinstance(value, str):
        value = value.strip()
    if value is None or value == "":
        if field["required"]:
            raise ValueError(f"{label} is required")
        return None if kind != "boolean" else False
    if kind == "boolean":
        if not isinstance(value, bool):
            raise ValueError(f"{label} must be on or off")
        return value
    if kind in ("integer", "number"):
        try:
            number = int(str(value)) if kind == "integer" else float(value)
        except (TypeError, ValueError):
            raise ValueError(f"{label} must be a number") from None
        low, high = field.get("min"), field.get("max")
        if number != number or (low is not None and number < low) or (high is not None and number > high):
            allowed = f"between {low} and {high}" if high is not None else f"{low} or more"
            raise ValueError(f"{label} must be {allowed}")
        return number
    if not isinstance(value, str) or len(value) > 50_000:
        raise ValueError(f"{label} is not valid")
    if kind != "longtext" and re.search(r"[\r\n\x00]", value):
        raise ValueError(f"{label} must be a single line")
    if kind == "url":
        if not re.fullmatch(r"https?://[^\s/?#]+[^\s?#]*", value):
            raise ValueError(f"{label} must be a web address starting with http:// or https://")
        return value.rstrip("/")
    if kind == "email" and not re.fullmatch(r"[^\s@<>]+@[^\s@<>]+", value):
        raise ValueError(f"{label} must be an email address")
    if kind == "select" and value not in [c["value"] for c in field["choices"]]:
        raise ValueError(f"{label} is not one of the choices")
    return value


def clean_provider(
    kind: str, type_: str, values: Dict[str, Any], saved: Optional[Tuple[Dict[str, Any], Dict[str, str]]] = None
) -> Tuple[Dict[str, Any], Dict[str, str]]:
    """
    Validate a provider form into ``(config, secrets)``.

    ``saved`` is the provider's current config and secrets when editing. A secret
    left empty keeps its saved value, unless the address it is sent to changed:
    then it must be entered again, so a saved key can't be redirected elsewhere.
    """
    fields = provider_fields(kind, type_)
    config = {f["key"]: clean_value(f, values.get(f["key"])) for f in fields if f["kind"] != "secret"}
    moved = saved is not None and any(
        f.get("destination") and config[f["key"]] != saved[0].get(f["key"]) for f in fields if f["kind"] != "secret"
    )
    secrets: Dict[str, str] = {}
    for f in fields:
        if f["kind"] != "secret":
            continue
        value = values.get(f["key"])
        if not value and saved is not None and saved[1].get(f["key"]):
            if moved:
                raise ValueError(f"Enter the {f['label']} again, because the address changed")
            value = saved[1][f["key"]]
        value = clean_value(f, value)
        if value:
            secrets[f["key"]] = value
    return config, secrets
