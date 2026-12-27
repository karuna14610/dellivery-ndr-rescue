"""Understanding what the customer said: deterministic rules first, optional LLM as a second opinion.

Rules handle the safety-critical signals (STOP, abuse, human, refund) and all extractions that touch
personal data (pincode, address, phone). The LLM only ever sees masked text and only returns labels."""
import json
import logging
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

import httpx

from .config import settings
from .pii import mask

log = logging.getLogger("nlu")


@dataclass
class NLU:
    stop: bool = False
    abuse: bool = False
    human: bool = False
    money: bool = False       # refund / discount / compensation talk
    yes: bool = False
    no: bool = False
    not_ordered: bool = False
    refuse: bool = False      # does not want the parcel / wants it returned
    prepaid: bool = False
    thanks: bool = False
    choice: int | None = None
    on_date: date | None = None  # resolved date the customer asked for (may be invalid, validated by the agent)
    date_given: bool = False
    slot: str | None = None
    pincode: str | None = None
    bad_pincode: bool = False  # something that looks like a pincode but is not 6 digits
    landmark: str | None = None
    city: str | None = None
    line1: str | None = None
    llm_used: bool = False
    llm_cost_usd: float = 0.0
    notes: list[str] = field(default_factory=list)


def _has(text: str, pattern: str) -> bool:
    return re.search(pattern, text, re.IGNORECASE) is not None


STOP_RE = r"(^|\W)(stop|unsubscribe|opt[\s-]?out)(\W|$)|(do not|don'?t|dont)\s+(message|contact|text|whatsapp|msg)|mat\s+(bhejo|bhejna|karo)\s+message|message\s+mat|msg\s+mat|band\s+karo\s+(message|msg)|मैसेज\s*मत|संदेश\s*बंद|मैसेज\s*बंद|अनसब्सक्राइब|மெசேஜ்\s*அனுப்பாத|அனுப்பாதீ|நிறுத்துங்கள்\s*மெசேஜ"
ABUSE_RE = (r"\b(fuck\w*|shit|bastard|idiot|stupid|asshole|bitch|scammers?|fraudsters?|cheaters?|moron|bloody fool|"
            r"bhenchod|behenchod|madarchod|mc|bc|chutiya|chutiye|gandu|harami|haramkhor|kamina|kamine|kutta|kutte|"
            r"bhosdike|bhosdi|randi|saala|saale|bewakoof|ullu)\b|चूतिया|मादरचोद|भोसड़ी|हरामी|कमीना|गांडू|बेवकूफ|कुत्ते|"
            r"தேவடியா|ஓத்தா|கூமுட்டை|பொறுக்கி|முட்டாள்|நாயே|பைத்தியம்")
HUMAN_RE = (r"\b(agent|human|real person|representative|customer\s*care|executive|support team|manager|"
            r"call me|call karo|call kar|phone karo|baat karni|baat karna|insaan)\b|एजेंट|इंसान|कॉल\s*करो|बात\s*करनी|बात\s*करना|"
            r"ஏஜென்ட்|ஆளிடம்|பேசணும்|பேச வேண்டும்|கால் பண்ணுங்க|call pannunga")
MONEY_RE = (r"\b(refund|money\s*back|discount|cash\s*back|cashback|compensation|coupon|voucher|free\s+of\s+cost|"
            r"paisa\s*wapas|paise\s*wapas|paisa\s*lauta|refund\s*chahiye|discount\s*chahiye|ripund|ritfund|"
            r"panam\s*thirumba|refund\s*venum|discount\s*venum)\b|रिफंड|पैसे\s*वापस|पैसा\s*वापस|डिस्काउंट|छूट|कैशबैक|"
            r"ரீஃபண்ட்|பணம்\s*திரும்ப|தள்ளுபடி")
NOT_ORDERED_RE = (r"(not|never|didn'?t|did\s+not|dint|haven'?t|have\s+not|no)\s+(order(ed)?|place[d]?|book(ed)?)|"
                  r"(did\s*n'?t|dint|never)\s+(order|place|book)|"
                  r"(maine|mene|humne)\s+(order|kuch|ye|yeh)?\s*(nahi|nahin|nhi)|order\s*(nahi|nahin|nhi)\s*(kiya|diya|kia)|"
                  r"(nahi|nahin|nhi)\s*(mangaya|mangwaya|manga|kiya\s+tha|diya\s+tha)|mera\s+order\s+nahi|"
                  r"fake\s+order|someone\s+else\s+ordered|galti\s+se|"
                  r"मैंने\s*(यह\s*|ये\s*)?(ऑर्डर|आर्डर)?\s*नहीं|ऑर्डर\s*नहीं\s*(किया|दिया)|मेरा\s*ऑर्डर\s*नहीं|नहीं\s*मंगाया|"
                  r"நான்\s*ஆர்டர்\s*(செய்யவில்லை|பண்ணவில்லை|பண்ணல)|ஆர்டர்\s*(செய்யவில்லை|பண்ணவில்லை|பண்ணல)|"
                  r"naan\s+order\s+(panna|pannala|pannave|seyyala)|order\s+pannala|naan\s+(order|book)\s+(panni|pannala)")
REFUSE_RE = (r"(don'?t|dont|do\s+not|no\s+longer)\s+want|cancel|return\s+(it|this|the\s+order|kar|karo)|send\s+(it\s+)?back|"
             r"take\s+it\s+back|wapas\s*(bhej|kar|le)|return\s*kar|(nahi|nahin|nhi)\s*(chahiye|lena)|mat\s*bhejo\s*(parcel|order)|"
             r"नहीं\s*चाहिए|कैंसल|वापस\s*(भेज|कर|ले)|रिटर्न|"
             r"வேண்டாம்|வேணாம்|கேன்சல்|திருப்பி\s*(அனுப்பு|அனுப்பிடு)|thirumba\s*anuppu|cancel\s*pannunga|venam|vendam|venda")
PREPAID_RE = (r"\b(pre[\s-]?paid|online\s*(pay|payment|paid)|pay\s*online|upi|already\s*paid|paid\s*already|advance\s*pay|"
              r"card\s*se|gpay|phonepe|paytm)\b|प्रीपेड|ऑनलाइन\s*(पे|पेमेंट|भुगतान)|ஆன்லைன்|ப்ரீபெய்ட்|ப்ரீபெய்டு")
THANKS_RE = r"\b(thanks|thank\s*you|thx|ty|shukriya|dhanyavaad|dhanyawad|nandri|great)\b|धन्यवाद|शुक्रिया|நன்றி"
YES_RE = (r"^\s*(yes|yeah|yep|yup|y|ok|okay|k|sure|fine|confirm(ed)?|correct|right|done|haan|han|ha|haa|hnji|ji|ji\s*haan|"
          r"theek|thik|theek\s*hai|thik\s*hai|sahi|bilkul|aam|aama|aamam|sari|seri|correct\s*ah|ok\s*sir)\b|"
          r"\b(yes|haan|bilkul|sahi\s*hai|theek\s*hai|thik\s*hai|confirm|that'?s\s*correct|aama|aamam)\b|^\s*(हाँ|हां|जी|ठीक|सही|बिल्कुल|ஆம்|ஆமாம்|சரி)|\b(हाँ|हां|ठीक\s*है|सही\s*है)\b|\b(ஆம்|ஆமாம்|சரி)\b")
NO_RE = (r"^\s*(no|nope|nah|n|nahi|nahin|nhi|na|naa|illai|illa|illaye|venda|vendam|wrong|galat)\b|"
         r"\b(not\s+correct|incorrect|wrong|galat|nahi\s+hai|nahin\s+hai)\b|^\s*(नहीं|ना|गलत|இல்லை|வேண்டாம்)|\b(नहीं|गलत|இல்லை)\b")

SLOT_PATTERNS = {
    "morning": r"\b(morning|morn|am|subah|subha|savere|kaalai|kalai|kaalaiyil)\b|सुबह|सवेरे|காலை",
    "afternoon": r"\b(afternoon|noon|dopahar|dophar|madhiyam|madhyaanam|mathiyam|lunch)\b|दोपहर|மதியம்|மத்தியானம்",
    "evening": r"\b(evening|eve|evng|shaam|sham|raat|night|maalai|malai|sayantaram|pm)\b|शाम|रात|மாலை|இரவு",
}
DAY_NAMES = {
    0: r"\b(monday|mon|somvar|somwar)\b|सोमवार|திங்கள்|திங்கட்கிழமை",
    1: r"\b(tuesday|tue|tues|mangalvar|mangalwar)\b|मंगलवार|செவ்வாய்|செவ்வாய்க்கிழமை",
    2: r"\b(wednesday|wed|budhvar|budhwar)\b|बुधवार|புதன்|புதன்கிழமை",
    3: r"\b(thursday|thu|thur|thurs|guruvar|veervar|brihaspativar)\b|गुरुवार|बृहस्पतिवार|வியாழன்|வியாழக்கிழமை",
    4: r"\b(friday|fri|shukravar|shukrawar)\b|शुक्रवार|வெள்ளி|வெள்ளிக்கிழமை",
    5: r"\b(saturday|sat|shanivar|shaniwar)\b|शनिवार|சனி|சனிக்கிழமை",
    6: r"\b(sunday|sun|ravivar|itwar|raviwar)\b|रविवार|इतवार|ஞாயிறு|ஞாயிற்றுக்கிழமை",
}
DAY_AFTER_RE = r"day\s+after(\s+tomorrow)?|parso|parson|parsoon|परसों|परसो|நாளை\s*மறுநாள்|naalai\s*marunaal|naalaiku\s*marunaal|marunaal"
TOMORROW_RE = r"\b(tomorrow|tmrw|tmr|tomorow|kal|naalai|nalai|naalaiku|nalaiku)\b|कल|நாளை"
TODAY_RE = r"\b(today|aaj|abhi|inniku|indru|innaiku|innaikku|now)\b|आज|இன்று|இன்னைக்கு"

CITIES = ["bengaluru", "bangalore", "chennai", "mumbai", "delhi", "new delhi", "hyderabad", "kolkata", "pune",
          "ahmedabad", "jaipur", "lucknow", "coimbatore", "madurai", "kochi", "cochin", "trichy", "tiruchirappalli",
          "salem", "vellore", "noida", "gurgaon", "gurugram", "ghaziabad", "faridabad", "chandigarh", "indore",
          "bhopal", "nagpur", "surat", "patna", "ranchi", "bhubaneswar", "visakhapatnam", "vizag", "mysuru", "mysore",
          "thiruvananthapuram", "trivandrum", "kanpur", "agra", "varanasi", "nashik", "thane", "vadodara",
          "tirunelveli", "erode", "tiruppur", "thanjavur", "puducherry", "pondicherry", "guwahati", "dehradun"]
LANDMARK_RE = re.compile(
    r"(?:landmark|near(?:by)?|opposite|opp\.?|behind|next\s+to|beside|paas\s+mein|ke\s+paas|के\s+पास|के\s+सामने|"
    r"அருகில்|பக்கத்தில்|எதிரில்)\s*[:\-]?\s*(.+?)(?=[,\n;]|\s+\d{6}\b|$)", re.IGNORECASE)


def parse_date(text: str, today: date) -> tuple[date | None, bool]:
    """Returns (date, given). `given` is True if the customer named a day at all, even if we cannot resolve it."""
    t = text.lower()
    if _has(t, DAY_AFTER_RE):
        return today + timedelta(days=2), True
    if _has(t, TOMORROW_RE):
        return today + timedelta(days=1), True
    if _has(t, TODAY_RE):
        return today, True
    for wd, pat in DAY_NAMES.items():
        if _has(t, pat):
            delta = (wd - today.weekday()) % 7
            return today + timedelta(days=delta), True
    m = re.search(r"(?<!\d)(\d{1,2})[/\-.](\d{1,2})(?:[/\-.](\d{2,4}))?(?!\d)", t)
    if m:
        d, mo = int(m.group(1)), int(m.group(2))
        y = int(m.group(3)) if m.group(3) else today.year
        y = y + 2000 if y < 100 else y
        try:
            res = date(y, mo, d)
            if not m.group(3) and res < today:
                res = date(y + 1, mo, d)
            return res, True
        except ValueError:
            return None, True
    m = re.search(r"\b(\d{1,2})(st|nd|rd|th)\b", t)
    if m:
        d = int(m.group(1))
        try:
            res = date(today.year, today.month, d)
            if res < today:
                nm = today.month % 12 + 1
                res = date(today.year + (1 if nm == 1 else 0), nm, d)
            return res, True
        except ValueError:
            return None, True
    return None, False


def valid_reattempt_dates(today: date) -> list[date]:
    """TMS rule: today to 3 days ahead (IST), never Sunday."""
    return [today + timedelta(days=i) for i in range(4) if (today + timedelta(days=i)).weekday() != 6]


def rule_nlu(text: str, today: date, known_names: list[str] | None = None) -> NLU:
    n = NLU()
    raw = text.strip()
    t = raw.lower()
    n.stop = _has(t, STOP_RE)
    n.abuse = _has(t, ABUSE_RE)
    n.human = _has(t, HUMAN_RE)
    n.money = _has(t, MONEY_RE)
    n.not_ordered = _has(t, NOT_ORDERED_RE)
    n.refuse = _has(t, REFUSE_RE)
    n.prepaid = _has(t, PREPAID_RE)
    n.thanks = _has(t, THANKS_RE)
    n.yes = _has(t, YES_RE)
    n.no = _has(t, NO_RE)
    if n.not_ordered:  # "I did not order" contains a "no"/"not" but is not an answer to a yes/no question
        n.no = False
    m = re.fullmatch(r"\s*([123])\s*[.)]?\s*", t)
    if m:
        n.choice = int(m.group(1))
        n.yes = False
    for slot, pat in SLOT_PATTERNS.items():
        if _has(t, pat):
            n.slot = slot
            break
    n.on_date, n.date_given = parse_date(t, today)
    # --- address pieces (extracted locally, never sent to an LLM) ---
    pins = re.findall(r"(?<!\d)([1-9]\d{5})(?!\d)", raw)
    if pins:
        n.pincode = pins[-1]
    elif re.search(r"(?<![\d/])\d{5}(?!\d)|(?<![\d/])\d{7}(?!\d)", raw) and not re.search(r"\d{10}", raw):
        n.bad_pincode = True
    lm = LANDMARK_RE.search(raw)
    if lm:
        n.landmark = lm.group(1).strip(" .,-")
    for c in CITIES:
        if re.search(rf"\b{c}\b", t):
            n.city = c.title() if c not in ("bengaluru", "bangalore") else "Bengaluru"
            break
    line = raw
    if lm:
        line = line.replace(lm.group(0), "")
    for p in pins:
        line = line.replace(p, "")
    if n.city:
        line = re.sub(rf"\b{n.city}\b", "", line, flags=re.IGNORECASE)
    line = re.sub(r"(?i)\b(my address is|address is|address|pincode|pin\s*code|pin|landmark)\b\s*[:\-]?", "", line)
    line = re.sub(r"(?<!\d)(?:\+?91[-\s]?)?[6-9]\d{9}(?!\d)", "", line)
    line = re.sub(r"\s+", " ", line).strip(" ,.-:;\n")
    if len(line) >= 5 and re.search(r"[A-Za-z\u0900-\u097F\u0B80-\u0BFF]", line) and len(line.split()) >= 2:
        n.line1 = line
    return n


# ---------------- optional LLM second opinion ----------------
LLM_SYSTEM = (
    "You classify one customer message in a delivery-failure chat for a logistics company. "
    "The customer may write English, Hindi, Hinglish or Tamil (script or Roman). "
    "Return ONLY JSON with keys: yes (bool), no (bool), not_ordered (bool: says they never placed the order), "
    "refuse (bool: does not want the parcel / wants it returned), prepaid (bool), wants_reschedule (bool), "
    "abusive (bool), wants_human (bool), asks_refund_or_discount (bool), "
    "slot (\"morning\"|\"afternoon\"|\"evening\"|null), day (\"today\"|\"tomorrow\"|\"day_after\"|null), "
    "language (\"en\"|\"hi\"|\"hinglish\"|\"ta\"). Personal data is replaced by tags like [PHONE]; ignore them."
)


def llm_nlu(masked_text: str, stage: str, reason: str) -> tuple[dict | None, float]:
    key = settings.anthropic_api_key
    if not key:
        return None, 0.0
    try:
        r = httpx.post(
            "https://api.anthropic.com/v1/messages",
            headers={"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"},
            json={"model": settings.llm_model, "max_tokens": 200, "system": LLM_SYSTEM,
                  "messages": [{"role": "user", "content": f"stage={stage}; failure_reason={reason}\nmessage: {masked_text}"}]},
            timeout=8.0,
        )
        r.raise_for_status()
        data = r.json()
        txt = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
        txt = txt[txt.find("{"): txt.rfind("}") + 1]
        usage = data.get("usage", {})
        cost = (usage.get("input_tokens", 0) * settings.llm_in_usd_per_mtok
                + usage.get("output_tokens", 0) * settings.llm_out_usd_per_mtok) / 1_000_000
        return json.loads(txt), cost
    except Exception as e:  # never let the LLM break a conversation
        log.warning("llm_nlu failed: %s", type(e).__name__)
        return None, 0.0


def analyse(text: str, today: date, stage: str, reason: str, names: list[str] | None = None,
            use_llm: bool = True) -> NLU:
    n = rule_nlu(text, today, names)
    # Safety-critical labels are decided by rules alone. Address stages never call the LLM (PII).
    if not use_llm or n.stop or n.abuse or n.pincode or stage in ("address",):
        return n
    unclear = not (n.yes or n.no or n.not_ordered or n.refuse or n.prepaid or n.slot or n.date_given
                   or n.choice or n.human or n.money or n.thanks or n.line1)
    if not unclear:
        return n
    out, cost = llm_nlu(mask(text, names), stage, reason)
    if not out:
        return n
    n.llm_used, n.llm_cost_usd = True, cost
    n.yes = n.yes or bool(out.get("yes"))
    n.no = n.no or bool(out.get("no"))
    n.not_ordered = n.not_ordered or bool(out.get("not_ordered"))
    n.refuse = n.refuse or bool(out.get("refuse"))
    n.prepaid = n.prepaid or bool(out.get("prepaid"))
    n.human = n.human or bool(out.get("wants_human"))
    n.money = n.money or bool(out.get("asks_refund_or_discount"))
    n.abuse = n.abuse or bool(out.get("abusive"))
    if not n.slot and out.get("slot") in ("morning", "afternoon", "evening"):
        n.slot = out["slot"]
    if not n.date_given and out.get("day") in ("today", "tomorrow", "day_after"):
        n.on_date = today + timedelta(days={"today": 0, "tomorrow": 1, "day_after": 2}[out["day"]])
        n.date_given = True
    return n
