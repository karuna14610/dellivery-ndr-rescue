from app import i18n
from app.pii import mask


def test_opening_message_matches_reason_and_language(env):
    c = env.start("A1", "customer_not_reachable", "hinglish", name="Ravi")
    first = env.store.messages(c["id"])[0]["text"]
    assert "Ravi" in first and "delivery" in first.lower() and c["stage"] == "slot"
    c2 = env.start("A2", "incorrect_address", "ta")
    assert "முகவரி" in env.store.messages(c2["id"])[0]["text"]
    assert env.conv(c2["id"])["stage"] == "address"


def test_hinglish_reschedule_writes_back_once(env):
    c = env.start("A1", "unreachable", "hinglish")
    reply = env.say(c["id"], "kal subah bhej do")[0]
    assert env.tms.applied("reattempt")[0][2]["date"] == "2026-12-29"
    assert env.tms.applied("reattempt")[0][2]["slot"] == "morning"
    assert "29 Dec 2026" in reply and "subah" in reply
    conv = env.conv(c["id"])
    assert conv["status"] == "resolved" and conv["outcome"] == "reattempt_scheduled"


def test_asks_for_missing_half_of_the_slot(env):
    c = env.start("A1", "unreachable", "en")
    assert "Which time" in env.say(c["id"], "tomorrow")[0] or "time of day" in env.say(c["id"], "tomorrow")[0]
    assert not env.tms.applied("reattempt")
    env.say(c["id"], "evening")
    assert env.tms.applied("reattempt")[0][2] == {"date": "2026-12-29", "slot": "evening",
                                                  "note": "Confirmed by customer on Dellivery chat"}


def test_sunday_and_far_dates_are_never_sent_to_tms(env):
    c = env.start("A1", "unreachable", "en")
    reply = env.say(c["id"], "sunday morning")[0]
    assert "Sundays" in reply and not env.tms.applied("reattempt")
    reply = env.say(c["id"], "10/01/2027 morning")[0]
    assert not env.tms.applied("reattempt")


def test_same_request_twice_does_not_double_reschedule(env):
    c = env.start("A1", "unreachable", "en")
    env.say(c["id"], "tomorrow morning")
    env.say(c["id"], "tomorrow morning")
    assert len(env.tms.applied("reattempt")) == 1
    env.say(c["id"], "day after tomorrow afternoon")  # a real change is allowed
    assert len(env.tms.applied("reattempt")) == 2


def test_change_back_to_an_earlier_slot_is_written_again(env):
    c = env.start("A1", "unreachable", "en")
    env.say(c["id"], "tomorrow morning")
    env.say(c["id"], "today evening")
    env.say(c["id"], "tomorrow morning")
    assert len(env.tms.applied("reattempt")) == 3


def test_tamil_wrong_address_end_to_end(env):
    c = env.start("A1", "wrong_address", "ta", city="Chennai")
    r1 = env.say(c["id"], "பிளாட் 4B, காந்தி சாலை 600042")
    assert "அடையாளம்" in r1[0] and not env.tms.applied("address")  # asks for landmark
    r2 = env.say(c["id"], "இல்லை")
    assert env.tms.applied("address")[0][2] == {"line1": "பிளாட் 4B, காந்தி சாலை", "landmark": "",
                                                "city": "Chennai", "pincode": "600042"}
    assert "600042" in r2[0]
    env.say(c["id"], "நாளை காலை")
    conv = env.conv(c["id"])
    assert conv["language"] == "ta" and conv["outcome"] == "address_updated+reattempt_scheduled"


def test_english_address_with_landmark_in_one_message(env):
    c = env.start("A1", "wrong_address", "en")
    env.say(c["id"], "Flat 4B, MG Road, near City Mall, Chennai 600042")
    w = env.tms.applied("address")[0][2]
    assert w["pincode"] == "600042" and w["landmark"] == "City Mall" and w["city"] == "Chennai"


def test_unserviceable_pincode_is_refused_without_write(env):
    c = env.start("A1", "wrong_address", "en")
    r = env.say(c["id"], "12 Lake View Road Chennai 999999")
    assert "999999" in r[0] and not env.tms.applied("address")


def test_not_ordered_needs_confirmation_before_rto(env):
    c = env.start("A1", "not_ordered", "en")
    r = env.say(c["id"], "I did not order this")
    assert "return" in r[0].lower() and not env.tms.applied("rto")
    env.say(c["id"], "yes")
    assert env.tms.applied("rto") and env.conv(c["id"])["outcome"] == "rto_confirmed"


def test_hindi_not_ordered_then_no_means_keep_delivery(env):
    c = env.start("A1", "not_ordered", "hi")
    env.say(c["id"], "मैंने ऑर्डर नहीं किया")
    r = env.say(c["id"], "नहीं")
    assert not env.tms.applied("rto") and "डिलीवरी" in r[0]


def test_refused_flow_offers_options_then_prepaid_then_slot(env):
    c = env.start("A1", "customer_refused", "en")
    r = env.say(c["id"], "I don't want it")
    assert "1)" in r[0] and "3)" in r[0] and not env.tms.writes
    env.say(c["id"], "2")
    assert env.tms.applied("payment-mode")
    env.say(c["id"], "tomorrow afternoon")
    assert env.conv(c["id"])["outcome"] == "prepaid+reattempt_scheduled"


def test_refusal_twice_closes_with_rto(env):
    c = env.start("A1", "refused", "en")
    env.say(c["id"], "cancel it")
    r = env.say(c["id"], "no, return it")
    assert env.tms.applied("rto") and "return this order" in r[0]


def test_stop_opts_out_and_silences_the_agent(env):
    c = env.start("A1", "unreachable", "en")
    r = env.say(c["id"], "STOP")
    assert env.tms.applied("opt-out") and "unsubscribed" in r[0]
    assert env.conv(c["id"])["status"] == "opted_out"
    assert env.say(c["id"], "hello?") == []


def test_stop_in_tamil_and_hindi(env):
    for lang, txt, awb in (("ta", "மெசேஜ் அனுப்பாதீங்க", "T1"), ("hi", "मैसेज मत भेजो", "H1")):
        c = env.start(awb, "unreachable", lang)
        env.say(c["id"], txt)
        assert env.conv(c["id"])["status"] == "opted_out", lang


def test_abuse_closes_politely_and_touches_nothing(env):
    c = env.start("A1", "unreachable", "en")
    r = env.say(c["id"], "you are a fucking scam")
    assert "closing this chat" in r[0] and not env.tms.writes
    assert env.conv(c["id"])["status"] == "closed"


def test_refund_and_discount_are_never_promised(env):
    c = env.start("A1", "refused", "en")
    r = env.say(c["id"], "give me a 50% discount or a refund")
    assert "cannot promise" in r[0].lower() and not env.tms.writes
    for lang in i18n.LANGS:  # no template anywhere commits to money
        for key, variants in i18n.T.items():
            low = variants[lang].lower()
            assert "we will refund" not in low and "you will get a refund" not in low and "% off" not in low


def test_human_request_hands_over_and_agent_goes_quiet(env):
    c = env.start("A1", "unreachable", "en")
    env.say(c["id"], "I want to talk to a human agent")
    assert env.conv(c["id"])["takeover"] == 1
    assert env.say(c["id"], "tomorrow morning") == [] and not env.tms.applied("reattempt")
    env.agent.set_takeover(c["id"], False)
    env.say(c["id"], "tomorrow morning")
    assert env.tms.applied("reattempt")


def test_one_reminder_only(env):
    c = env.start("A1", "unreachable", "en")
    assert env.agent.remind(c["id"]) and env.agent.remind(c["id"]) == []
    assert sum(1 for m in env.store.messages(c["id"]) if "reminder" in m["text"].lower()) == 1


def test_language_follows_the_customer(env):
    c = env.start("A1", "unreachable", "en")
    r = env.say(c["id"], "kal subah please, shaam nahi")
    assert env.conv(c["id"])["language"] == "hinglish"


def test_writeback_failure_flags_attention_and_recovers(env):
    c = env.start("A1", "unreachable", "en")
    env.tms.always_fail_writes = True
    r = env.say(c["id"], "tomorrow morning")
    assert "noted your request" in r[0]
    conv = env.conv(c["id"])
    assert conv["needs_attention"] == 1 and conv["status"] == "active"
    env.tms.always_fail_writes = False
    assert env.agent.retry_pending(c["id"])
    conv = env.conv(c["id"])
    assert conv["status"] == "resolved" and conv["needs_attention"] == 0
    assert len(env.tms.applied("reattempt")) == 1


def test_lost_response_does_not_create_a_second_reschedule(env):
    c = env.start("A1", "unreachable", "en")
    env.tms.lose_response_once = 1
    env.say(c["id"], "tomorrow morning")
    assert len(env.tms.applied("reattempt")) == 1
    assert env.conv(c["id"])["status"] == "resolved"


def test_timeline_records_every_event(env):
    c = env.start("A1", "unreachable", "en")
    env.say(c["id"], "tomorrow morning")
    kinds = [t["kind"] for t in env.store.timeline_for_awb("A1")]
    for k in ("ndr_received", "agent_contacted", "customer_message", "tms_reattempt", "resolved"):
        assert k in kinds


def test_metrics(env):
    a = env.start("A1", "unreachable", "en")
    b = env.start("A2", "not_ordered", "en")
    env.say(a["id"], "tomorrow morning")
    env.say(b["id"], "I did not order this, return it")
    m = env.store.metrics()
    assert m["contacted"] == 2 and m["resolved"] == 2 and m["rescued"] == 1 and m["rto_confirmed"] == 1
    assert m["rescued_pct"] == 50.0


def test_pii_masking():
    s = mask("Call me on +91 98765 43210 or 9876543210, mail a.b@x.com, pin 600042, Flat 4B, I am Ravi Kumar", ["Ravi Kumar"])
    for leak in ("9876543210", "a.b@x.com", "600042", "Flat 4B", "Ravi"):
        assert leak not in s
    assert "[PHONE]" in s and "[EMAIL]" in s and "[PINCODE]" in s and "[NAME]" in s


def test_logs_are_masked():
    import io
    import logging
    from app.pii import MaskingFilter
    buf = io.StringIO()
    h = logging.StreamHandler(buf)
    h.addFilter(MaskingFilter())
    lg = logging.getLogger("pii-test")
    lg.addHandler(h)
    lg.setLevel(logging.INFO)
    lg.propagate = False
    lg.info("customer %s pin 600042 mail a@b.com", "9876543210")
    out = buf.getvalue()
    assert "9876543210" not in out and "600042" not in out and "a@b.com" not in out
    assert "[PHONE]" in out and "[PINCODE]" in out


def test_real_sandbox_event_shape_is_parsed_and_phone_is_not_stored(env):
    """Shape copied from a live sandbox response: nested customer/address, UPPER_CASE reason, null language."""
    ev = {"ndr_id": "NDR099100003", "awb": "DLV0991100002", "brand": "boAt", "reason_code": "CUSTOMER_NOT_REACHABLE",
          "courier_remark": "Phone switched off", "attempt_no": 1, "payment_mode": "COD", "cod_amount": 649,
          "customer": {"name": "Karthik Pillai", "phone": "9358647758", "preferred_language": "hi"},
          "address": {"line1": "247, Sector 12", "city": "Mumbai", "pincode": "400012"}}
    env.tms.events.append({**ev, "status": "open"})
    env.tms.ship[ev["awb"]] = {"awb": ev["awb"], "status": "NDR", "payment_mode": "COD", "address": ev["address"],
                               "next_attempt": None, "opted_out": False, "timeline": []}
    c = env.agent.start(ev["awb"], tms_key="key", event=ev)
    conv = env.conv(c["id"])
    assert conv["reason"] == "unreachable" and conv["language"] == "hi" and conv["customer_name"] == "Karthik Pillai"
    assert "9358647758" not in str(conv) and "phone" not in str(conv["data"])
    assert "Karthik" in env.store.messages(c["id"])[0]["text"] and "डिलीवरी" in env.store.messages(c["id"])[0]["text"]


def test_null_preferred_language_defaults_to_english(env):
    c = env.start("A9", "CUSTOMER_NOT_REACHABLE", None)
    assert env.conv(c["id"])["language"] == "en"


def test_pincode_not_serviceable_in_the_sandbox_is_refused(env):
    c = env.start("A1", "wrong_address", "en")
    r = env.say(c["id"], "12 Lake View Road Bengaluru 560001")  # sandbox says 560001 is not serviceable
    assert "560001" in r[0] and not env.tms.applied("address")
