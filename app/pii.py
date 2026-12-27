"""PII masking. Used for (a) every LLM prompt and (b) every log line."""
import logging
import re

PHONE = re.compile(r"(?<!\d)(?:\+?91[-\s]?)?[6-9]\d{9}(?!\d)")
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
PINCODE = re.compile(r"(?<!\d)[1-9]\d{5}(?!\d)")
ADDR_HINT = re.compile(
    r"\b(flat|house|plot|door|room|block|tower|no\.?|#)\s*[:\-]?\s*[\w/\-]+", re.IGNORECASE)
LONG_DIGITS = re.compile(r"(?<!\d)\d{9,}(?!\d)")  # card/account-like numbers


def mask(text: str, names: list[str] | None = None) -> str:
    if not text:
        return text
    out = EMAIL.sub("[EMAIL]", text)
    out = PHONE.sub("[PHONE]", out)
    out = LONG_DIGITS.sub("[NUMBER]", out)
    out = PINCODE.sub("[PINCODE]", out)
    out = ADDR_HINT.sub("[ADDRESS]", out)
    for n in names or []:
        n = (n or "").strip()
        if len(n) >= 2:
            out = re.sub(re.escape(n), "[NAME]", out, flags=re.IGNORECASE)
    return out


class MaskingFilter(logging.Filter):
    """Masks PII in every log record, including formatted args."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            record.msg = mask(record.getMessage())
            record.args = ()
        except Exception:
            pass
        return True


def install_log_masking() -> None:
    root = logging.getLogger()
    if not any(isinstance(f, MaskingFilter) for f in root.filters):
        root.addFilter(MaskingFilter())
    for h in root.handlers:
        if not any(isinstance(f, MaskingFilter) for f in h.filters):
            h.addFilter(MaskingFilter())
