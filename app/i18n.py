"""All customer-facing text lives here, as fixed templates in 4 languages.

The LLM never writes replies: it only classifies what the customer said. That is how we guarantee
the agent can never promise a refund or a discount (M6)."""
import re

LANGS = ("en", "hi", "hinglish", "ta")

SLOT_NAMES = {
    "en": {"morning": "morning", "afternoon": "afternoon", "evening": "evening"},
    "hi": {"morning": "सुबह", "afternoon": "दोपहर", "evening": "शाम"},
    "hinglish": {"morning": "subah", "afternoon": "dopahar", "evening": "shaam"},
    "ta": {"morning": "காலை", "afternoon": "மதியம்", "evening": "மாலை"},
}

T: dict[str, dict[str, str]] = {
    "open_unreachable": {
        "en": "Hi {name}, this is Dellivery. We tried to deliver your order ({awb}) but could not reach you. When should we try again? Please share a day and a time (morning, afternoon or evening).",
        "hi": "नमस्ते {name}, यह Dellivery की ओर से है। हमने आपके ऑर्डर ({awb}) की डिलीवरी की कोशिश की, लेकिन आपसे संपर्क नहीं हो पाया। आप किस दिन और किस समय (सुबह, दोपहर या शाम) डिलीवरी चाहेंगे?",
        "hinglish": "Namaste {name}, yeh Dellivery ki taraf se hai. Humne aapke order ({awb}) ki delivery ki koshish ki, lekin aapse sampark nahi ho paya. Aap kis din aur kis time (subah, dopahar ya shaam) delivery chahenge?",
        "ta": "வணக்கம் {name}, இது Dellivery-யிலிருந்து. உங்கள் ஆர்டரை ({awb}) டெலிவரி செய்ய முயன்றோம், ஆனால் உங்களைத் தொடர்பு கொள்ள முடியவில்லை. எந்த நாள், எந்த நேரத்தில் (காலை, மதியம் அல்லது மாலை) டெலிவரி செய்யலாம்?",
    },
    "open_wrong_address": {
        "en": "Hi {name}, this is Dellivery. We could not deliver your order ({awb}) because the address looks incomplete or incorrect. Please share the full address, a nearby landmark and the 6-digit pincode.",
        "hi": "नमस्ते {name}, यह Dellivery की ओर से है। आपके ऑर्डर ({awb}) का पता अधूरा या गलत लग रहा है, इसलिए डिलीवरी नहीं हो पाई। कृपया पूरा पता, पास का कोई लैंडमार्क और 6 अंकों का पिनकोड भेजें।",
        "hinglish": "Namaste {name}, yeh Dellivery ki taraf se hai. Aapke order ({awb}) ka address adhoora ya galat lag raha hai, isliye delivery nahi ho payi. Kripya poora address, paas ka landmark aur 6 digit pincode bhejiye.",
        "ta": "வணக்கம் {name}, இது Dellivery-யிலிருந்து. உங்கள் ஆர்டரின் ({awb}) முகவரி முழுமையற்றதாக அல்லது தவறாக இருப்பதால் டெலிவரி செய்ய முடியவில்லை. தயவுசெய்து முழு முகவரி, அருகிலுள்ள அடையாளம் (landmark) மற்றும் 6 இலக்க பின்கோடு அனுப்புங்கள்.",
    },
    "open_not_ordered": {
        "en": "Hi {name}, this is Dellivery. A cash-on-delivery attempt was made for order {awb}. Did you place this order?",
        "hi": "नमस्ते {name}, यह Dellivery की ओर से है। आपके ऑर्डर ({awb}) की कैश-ऑन-डिलीवरी की कोशिश की गई थी। क्या आपने यह ऑर्डर किया था?",
        "hinglish": "Namaste {name}, yeh Dellivery ki taraf se hai. Aapke order ({awb}) ki cash-on-delivery ki koshish ki gayi thi. Kya aapne yeh order kiya tha?",
        "ta": "வணக்கம் {name}, இது Dellivery-யிலிருந்து. உங்கள் ஆர்டருக்கு ({awb}) கேஷ் ஆன் டெலிவரி முயற்சி செய்யப்பட்டது. இந்த ஆர்டரை நீங்கள் செய்தீர்களா?",
    },
    "open_refused": {
        "en": "Hi {name}, this is Dellivery. Your order ({awb}) was not accepted at delivery. Could you tell us what went wrong? We can arrange another attempt, or switch the order to prepaid if you prefer.",
        "hi": "नमस्ते {name}, यह Dellivery की ओर से है। डिलीवरी के समय आपका ऑर्डर ({awb}) स्वीकार नहीं किया गया। क्या आप बता सकते हैं कि क्या समस्या हुई? हम दोबारा डिलीवरी करा सकते हैं, या चाहें तो प्रीपेड में बदल सकते हैं।",
        "hinglish": "Namaste {name}, yeh Dellivery ki taraf se hai. Delivery ke time aapka order ({awb}) accept nahi kiya gaya. Kya aap bata sakte hain kya dikkat hui? Hum dobara delivery kara sakte hain, ya chahein to prepaid mein badal sakte hain.",
        "ta": "வணக்கம் {name}, இது Dellivery-யிலிருந்து. டெலிவரியின் போது உங்கள் ஆர்டர் ({awb}) ஏற்கப்படவில்லை. என்ன பிரச்சனை என்று சொல்ல முடியுமா? மீண்டும் டெலிவரி செய்யலாம், அல்லது விரும்பினால் ப்ரீபெய்டாக மாற்றலாம்.",
    },
    "open_generic": {
        "en": "Hi {name}, this is Dellivery. We could not deliver your order ({awb}). Shall we try again? Please share a day and a time.",
        "hi": "नमस्ते {name}, यह Dellivery की ओर से है। आपके ऑर्डर ({awb}) की डिलीवरी नहीं हो पाई। क्या हम दोबारा कोशिश करें? कृपया दिन और समय बताएं।",
        "hinglish": "Namaste {name}, yeh Dellivery ki taraf se hai. Aapke order ({awb}) ki delivery nahi ho payi. Kya hum dobara koshish karein? Kripya din aur time batayein.",
        "ta": "வணக்கம் {name}, இது Dellivery-யிலிருந்து. உங்கள் ஆர்டரை ({awb}) டெலிவரி செய்ய முடியவில்லை. மீண்டும் முயற்சிக்கலாமா? தயவுசெய்து நாளும் நேரமும் சொல்லுங்கள்.",
    },
    "ask_slot": {
        "en": "Which day and time suits you? We can deliver from today up to 3 days ahead (not on Sundays), in the morning, afternoon or evening.",
        "hi": "कृपया दिन और समय बताएं। हम आज से अगले 3 दिनों के भीतर डिलीवरी कर सकते हैं (रविवार को नहीं), सुबह, दोपहर या शाम में।",
        "hinglish": "Kripya din aur time batayein. Hum aaj se agle 3 din ke andar delivery kar sakte hain (Sunday ko nahi), subah, dopahar ya shaam mein.",
        "ta": "தயவுசெய்து நாளும் நேரமும் சொல்லுங்கள். இன்று முதல் அடுத்த 3 நாட்களுக்குள் (ஞாயிற்றுக்கிழமை தவிர) காலை, மதியம் அல்லது மாலை டெலிவரி செய்யலாம்.",
    },
    "ask_slot_time": {
        "en": "Which time of day suits you: morning, afternoon or evening?",
        "hi": "आपको किस समय सुविधा होगी: सुबह, दोपहर या शाम?",
        "hinglish": "Aapko kis time suvidha hogi: subah, dopahar ya shaam?",
        "ta": "எந்த நேரம் வசதி: காலை, மதியம் அல்லது மாலை?",
    },
    "ask_slot_date": {
        "en": "Which day should we deliver? We can deliver within the next 3 days, except Sundays.",
        "hi": "किस दिन डिलीवरी करें? हम अगले 3 दिनों में डिलीवरी कर सकते हैं, रविवार को छोड़कर।",
        "hinglish": "Kis din delivery karein? Hum agle 3 din mein delivery kar sakte hain, Sunday ko chhodkar.",
        "ta": "எந்த நாளில் டெலிவரி செய்யலாம்? ஞாயிற்றுக்கிழமை தவிர அடுத்த 3 நாட்களுக்குள் செய்யலாம்.",
    },
    "invalid_date": {
        "en": "We can only schedule within the next 3 days, and not on Sundays. Would {suggest} work for you?",
        "hi": "हम केवल अगले 3 दिनों के भीतर ही डिलीवरी तय कर सकते हैं, और रविवार को नहीं। क्या {suggest} ठीक रहेगा?",
        "hinglish": "Hum sirf agle 3 din ke andar hi delivery tay kar sakte hain, aur Sunday ko nahi. Kya {suggest} theek rahega?",
        "ta": "அடுத்த 3 நாட்களுக்குள் மட்டுமே, ஞாயிற்றுக்கிழமை தவிர, டெலிவரி ஏற்பாடு செய்ய முடியும். {suggest} சரியாக இருக்குமா?",
    },
    "done_slot": {
        "en": "Done! Your delivery is scheduled for {date} in the {slot}. Please keep your phone reachable. If you want to change it, just send a new day and time. Thank you!",
        "hi": "हो गया! आपकी डिलीवरी {date} को {slot} के लिए तय हो गई है। कृपया अपना फोन चालू रखें। बदलाव के लिए नया दिन और समय लिखें। धन्यवाद!",
        "hinglish": "Ho gaya! Aapki delivery {date} ko {slot} ke liye tay ho gayi hai. Kripya apna phone chalu rakhein. Badlav ke liye naya din aur time likhein. Dhanyavaad!",
        "ta": "முடிந்தது! உங்கள் டெலிவரி {date} அன்று {slot} நேரத்திற்கு ஏற்பாடு செய்யப்பட்டுள்ளது. தயவுசெய்து உங்கள் தொலைபேசியை அணுகக்கூடியதாக வைத்திருங்கள். மாற்ற வேண்டுமெனில் புதிய நாளும் நேரமும் எழுதுங்கள். நன்றி!",
    },
    "ask_address": {
        "en": "Please share the full address (house/flat number, street, area), a nearby landmark and the 6-digit pincode.",
        "hi": "कृपया पूरा पता (मकान/फ्लैट नंबर, गली, इलाका), पास का लैंडमार्क और 6 अंकों का पिनकोड भेजें।",
        "hinglish": "Kripya poora address (ghar/flat number, gali, area), paas ka landmark aur 6 digit pincode bhejiye.",
        "ta": "தயவுசெய்து முழு முகவரி (வீட்டு எண், தெரு, பகுதி), அருகிலுள்ள அடையாளம் மற்றும் 6 இலக்க பின்கோடு அனுப்புங்கள்.",
    },
    "ask_pincode": {
        "en": "Could you share the 6-digit pincode?",
        "hi": "कृपया 6 अंकों का पिनकोड बताएं।",
        "hinglish": "Kripya 6 digit ka pincode batayein.",
        "ta": "தயவுசெய்து 6 இலக்க பின்கோடு சொல்லுங்கள்.",
    },
    "ask_line1": {
        "en": "Please share the house/flat number and the street or area name.",
        "hi": "कृपया मकान/फ्लैट नंबर और गली या इलाके का नाम बताएं।",
        "hinglish": "Kripya ghar/flat number aur gali ya area ka naam batayein.",
        "ta": "தயவுசெய்து வீட்டு/ஃபிளாட் எண் மற்றும் தெரு அல்லது பகுதி பெயரைச் சொல்லுங்கள்.",
    },
    "ask_landmark": {
        "en": "Is there a landmark nearby that will help our delivery partner find you? (Reply 'no' if there is none.)",
        "hi": "क्या पास में कोई लैंडमार्क है जिससे हमारे डिलीवरी पार्टनर को आपका घर ढूंढने में आसानी हो? (नहीं है तो 'नहीं' लिखें।)",
        "hinglish": "Kya paas mein koi landmark hai jisse hamare delivery partner ko aapka ghar dhundhne mein aasani ho? (Nahi hai to 'nahi' likhein.)",
        "ta": "டெலிவரி பார்ட்னர் உங்கள் வீட்டைக் கண்டுபிடிக்க உதவும் அருகிலுள்ள அடையாளம் ஏதேனும் உள்ளதா? (இல்லை என்றால் 'இல்லை' என்று எழுதுங்கள்.)",
    },
    "ask_city": {
        "en": "Which city is this address in?",
        "hi": "यह पता किस शहर में है?",
        "hinglish": "Yeh address kis shehar mein hai?",
        "ta": "இந்த முகவரி எந்த நகரத்தில் உள்ளது?",
    },
    "pincode_invalid": {
        "en": "That does not look like a valid 6-digit pincode. Could you check and send it again?",
        "hi": "यह 6 अंकों का सही पिनकोड नहीं लग रहा। कृपया जांचकर दोबारा भेजें।",
        "hinglish": "Yeh 6 digit ka sahi pincode nahi lag raha. Kripya check karke dobara bhejiye.",
        "ta": "இது சரியான 6 இலக்க பின்கோடு போல இல்லை. சரிபார்த்து மீண்டும் அனுப்புங்கள்.",
    },
    "pincode_unserviceable": {
        "en": "Sorry, we do not deliver to pincode {pincode} yet. Is there another address or pincode where we can deliver?",
        "hi": "माफ़ कीजिए, हम अभी पिनकोड {pincode} पर डिलीवरी नहीं करते। क्या कोई और पता या पिनकोड है जहां हम डिलीवरी कर सकें?",
        "hinglish": "Maaf kijiye, hum abhi pincode {pincode} par delivery nahi karte. Kya koi aur address ya pincode hai jahan hum delivery kar sakein?",
        "ta": "மன்னிக்கவும், பின்கோடு {pincode}-க்கு இப்போது டெலிவரி செய்ய முடியாது. வேறு முகவரி அல்லது பின்கோடு உள்ளதா?",
    },
    "done_address": {
        "en": "Thank you! Your address is updated: {line1}, landmark: {landmark}, {city} - {pincode}. Which day and time suits you for delivery?",
        "hi": "धन्यवाद! आपका पता अपडेट हो गया: {line1}, लैंडमार्क: {landmark}, {city} - {pincode}। अब बताइए, किस दिन और समय डिलीवरी करें?",
        "hinglish": "Dhanyavaad! Aapka address update ho gaya: {line1}, landmark: {landmark}, {city} - {pincode}. Ab batayein, kis din aur time delivery karein?",
        "ta": "நன்றி! உங்கள் முகவரி புதுப்பிக்கப்பட்டது: {line1}, அடையாளம்: {landmark}, {city} - {pincode}. இப்போது எந்த நாளும் நேரமும் டெலிவரிக்கு வசதி?",
    },
    "ask_confirm_rto": {
        "en": "Understood. Just to confirm: you did not place this order, and we will return it to the seller. Is that correct? (yes/no)",
        "hi": "समझ गया। पुष्टि के लिए: आपने यह ऑर्डर नहीं किया था और हम इसे विक्रेता को वापस भेज देंगे। क्या यह सही है? (हाँ/नहीं)",
        "hinglish": "Samajh gaya. Pushti ke liye: aapne yeh order nahi kiya tha aur hum ise seller ko wapas bhej denge. Kya yeh sahi hai? (haan/nahi)",
        "ta": "புரிகிறது. உறுதிப்படுத்த: இந்த ஆர்டரை நீங்கள் செய்யவில்லை, நாங்கள் இதை விற்பனையாளருக்குத் திருப்பி அனுப்புவோம். இது சரியா? (ஆம்/இல்லை)",
    },
    "done_rto": {
        "en": "Noted. We will return this order to the seller. Sorry for the inconvenience, and thank you for letting us know.",
        "hi": "ठीक है, हमने नोट कर लिया। यह ऑर्डर विक्रेता को वापस भेज दिया जाएगा। असुविधा के लिए खेद है, और बताने के लिए धन्यवाद।",
        "hinglish": "Theek hai, humne note kar liya. Yeh order seller ko wapas bhej diya jayega. Asuvidha ke liye khed hai, aur batane ke liye dhanyavaad.",
        "ta": "சரி, குறித்துக்கொண்டோம். இந்த ஆர்டர் விற்பனையாளருக்குத் திருப்பி அனுப்பப்படும். சிரமத்திற்கு மன்னிக்கவும், தெரிவித்ததற்கு நன்றி.",
    },
    "offer_options": {
        "en": "Thank you for telling us. What would you like? 1) Another delivery attempt 2) Switch to prepaid so no cash is needed at delivery 3) Return the order to the seller. Please reply 1, 2 or 3.",
        "hi": "बताने के लिए धन्यवाद। आप क्या चाहेंगे? 1) दोबारा डिलीवरी 2) प्रीपेड में बदलना ताकि डिलीवरी पर नकद न देना पड़े 3) ऑर्डर विक्रेता को वापस भेजना। कृपया 1, 2 या 3 लिखें।",
        "hinglish": "Batane ke liye dhanyavaad. Aap kya chahenge? 1) Dobara delivery 2) Prepaid mein badalna taaki delivery par cash na dena pade 3) Order seller ko wapas bhejna. Kripya 1, 2 ya 3 likhein.",
        "ta": "தெரிவித்ததற்கு நன்றி. நீங்கள் என்ன விரும்புகிறீர்கள்? 1) மீண்டும் டெலிவரி 2) ப்ரீபெய்டாக மாற்றுதல், டெலிவரியின் போது பணம் தர வேண்டாம் 3) ஆர்டரை விற்பனையாளருக்குத் திருப்பி அனுப்புதல். தயவுசெய்து 1, 2 அல்லது 3 என்று எழுதுங்கள்.",
    },
    "done_prepaid": {
        "en": "Done! Your order is now marked as prepaid. Which day and time suits you for delivery?",
        "hi": "हो गया! आपका ऑर्डर प्रीपेड में बदल दिया गया है। अब बताइए, किस दिन और समय डिलीवरी करें?",
        "hinglish": "Ho gaya! Aapka order prepaid mein badal diya gaya hai. Ab batayein, kis din aur time delivery karein?",
        "ta": "முடிந்தது! உங்கள் ஆர்டர் ப்ரீபெய்டாக மாற்றப்பட்டது. இப்போது எந்த நாளும் நேரமும் டெலிவரிக்கு வசதி?",
    },
    "reminder": {
        "en": "Hi {name}, a gentle reminder about your order {awb}. Please reply when you can so we can arrange your delivery.",
        "hi": "नमस्ते {name}, आपके ऑर्डर ({awb}) के बारे में एक छोटा रिमाइंडर। कृपया जब सुविधा हो जवाब दें ताकि हम डिलीवरी तय कर सकें।",
        "hinglish": "Namaste {name}, aapke order ({awb}) ke baare mein ek chhota reminder. Kripya jab suvidha ho jawab dein taaki hum delivery tay kar sakein.",
        "ta": "வணக்கம் {name}, உங்கள் ஆர்டர் ({awb}) பற்றிய சிறிய நினைவூட்டல். டெலிவரி ஏற்பாடு செய்ய, வசதிப்படும் போது பதில் அனுப்புங்கள்.",
    },
    "abuse_close": {
        "en": "We are sorry we could not help. We are closing this chat now; our team may reach out if needed. Thank you.",
        "hi": "माफ़ कीजिए कि हम आपकी मदद नहीं कर पाए। हम यह चैट बंद कर रहे हैं; ज़रूरत हो तो हमारी टीम संपर्क करेगी। धन्यवाद।",
        "hinglish": "Maaf kijiye ki hum aapki madad nahi kar paye. Hum yeh chat band kar rahe hain; zaroorat hui to hamari team sampark karegi. Dhanyavaad.",
        "ta": "உங்களுக்கு உதவ முடியாமல் போனதற்கு வருந்துகிறோம். இந்த உரையாடலை முடிக்கிறோம்; தேவைப்பட்டால் எங்கள் குழு தொடர்பு கொள்ளும். நன்றி.",
    },
    "opt_out": {
        "en": "You have been unsubscribed. You will not receive further messages from us about this order. Thank you.",
        "hi": "आपको अनसब्सक्राइब कर दिया गया है। इस ऑर्डर के लिए अब आपको हमारी ओर से संदेश नहीं मिलेंगे। धन्यवाद।",
        "hinglish": "Aapko unsubscribe kar diya gaya hai. Is order ke liye ab aapko hamari taraf se message nahi milenge. Dhanyavaad.",
        "ta": "நீங்கள் குழுவிலகப்பட்டீர்கள். இந்த ஆர்டருக்காக இனி எங்களிடமிருந்து செய்திகள் வராது. நன்றி.",
    },
    "no_promise": {
        "en": "I am sorry, I cannot promise refunds or discounts here; the seller decides those. I can help with your delivery though. Shall I arrange another attempt?",
        "hi": "माफ़ कीजिए, मैं यहां रिफंड या डिस्काउंट का वादा नहीं कर सकता/सकती; यह विक्रेता तय करता है। मैं आपकी डिलीवरी में मदद कर सकता/सकती हूं। क्या मैं दोबारा डिलीवरी तय करूं?",
        "hinglish": "Maaf kijiye, main yahan refund ya discount ka vaada nahi kar sakta/sakti; yeh seller tay karta hai. Main aapki delivery mein madad kar sakta/sakti hoon. Kya main dobara delivery tay karoon?",
        "ta": "மன்னிக்கவும், இங்கே பணத்தைத் திரும்பத் தருவதாகவோ தள்ளுபடி தருவதாகவோ என்னால் உறுதி அளிக்க முடியாது; அதை விற்பனையாளர் தீர்மானிப்பார். உங்கள் டெலிவரிக்கு நான் உதவ முடியும். மீண்டும் டெலிவரி ஏற்பாடு செய்யலாமா?",
    },
    "handover": {
        "en": "Sure, I am connecting you with our support team. They will reply here shortly.",
        "hi": "ज़रूर, मैं आपको हमारी सपोर्ट टीम से जोड़ रहा/रही हूं। वे जल्द ही यहीं जवाब देंगे।",
        "hinglish": "Zaroor, main aapko hamari support team se jod raha/rahi hoon. Woh jaldi hi yahin jawab denge.",
        "ta": "நிச்சயமாக, உங்களை எங்கள் ஆதரவுக் குழுவுடன் இணைக்கிறேன். அவர்கள் விரைவில் இங்கேயே பதிலளிப்பார்கள்.",
    },
    "clarify": {
        "en": "Sorry, I did not quite understand.",
        "hi": "माफ़ कीजिए, मैं समझ नहीं पाया/पाई।",
        "hinglish": "Maaf kijiye, main samajh nahi paya/payi.",
        "ta": "மன்னிக்கவும், எனக்குப் புரியவில்லை.",
    },
    "writeback_failed": {
        "en": "Thank you, I have noted your request. Our team will confirm the update with you shortly.",
        "hi": "धन्यवाद, मैंने आपका अनुरोध नोट कर लिया है। हमारी टीम जल्द ही अपडेट की पुष्टि करेगी।",
        "hinglish": "Dhanyavaad, maine aapka request note kar liya hai. Hamari team jaldi hi update ki pushti karegi.",
        "ta": "நன்றி, உங்கள் கோரிக்கையை குறித்துக்கொண்டேன். எங்கள் குழு விரைவில் புதுப்பிப்பை உறுதிப்படுத்தும்.",
    },
    "already_done": {
        "en": "Your request is already recorded. To change it, send a new day and time, or write 'agent' to talk to our team.",
        "hi": "आपका अनुरोध दर्ज हो चुका है। बदलाव के लिए नया दिन/समय लिखें, या हमारी टीम से बात करने के लिए 'agent' लिखें।",
        "hinglish": "Aapka request darj ho chuka hai. Badlav ke liye naya din/time likhein, ya team se baat karne ke liye 'agent' likhein.",
        "ta": "உங்கள் கோரிக்கை பதிவாகிவிட்டது. மாற்ற புதிய நாள்/நேரம் எழுதுங்கள், அல்லது எங்கள் குழுவிடம் பேச 'agent' என்று எழுதுங்கள்.",
    },
    "ack_thanks": {
        "en": "You are welcome! Everything is set for your delivery.",
        "hi": "आपका स्वागत है! आपकी डिलीवरी के लिए सब तय है।",
        "hinglish": "Aapka swagat hai! Aapki delivery ke liye sab tay hai.",
        "ta": "வரவேற்கிறோம்! உங்கள் டெலிவரிக்கான ஏற்பாடுகள் முடிந்தன.",
    },
    "closed": {
        "en": "This conversation is closed. Our team will contact you if anything else is needed.",
        "hi": "यह बातचीत बंद हो चुकी है। ज़रूरत होगी तो हमारी टीम संपर्क करेगी।",
        "hinglish": "Yeh baatcheet band ho chuki hai. Zaroorat hui to hamari team sampark karegi.",
        "ta": "இந்த உரையாடல் முடிந்துவிட்டது. தேவைப்பட்டால் எங்கள் குழு தொடர்பு கொள்ளும்.",
    },
}


def norm_lang(value: str | None, default: str = "en") -> str:
    v = (value or "").strip().lower()
    if v in ("hi", "hindi", "hin", "hi-in", "devanagari"):
        return "hi"
    if v in ("ta", "tamil", "tam", "ta-in"):
        return "ta"
    if v in ("hinglish", "hi-latn", "hi_en", "hi-en", "romanhindi", "roman hindi"):
        return "hinglish"
    if v in ("en", "english", "eng", "en-in"):
        return "en"
    return default


def render(key: str, lang: str, **kw) -> str:
    lang = lang if lang in LANGS else "en"
    kw.setdefault("name", "")
    text = T[key][lang].format(**kw)
    return re.sub(r"\s+,", ",", re.sub(r"  +", " ", text)).replace("Hi ,", "Hi,").replace("नमस्ते ,", "नमस्ते,") \
        .replace("Namaste ,", "Namaste,").replace("வணக்கம் ,", "வணக்கம்,").strip()


HINGLISH_WORDS = {
    "haan", "han", "nahi", "nahin", "kal", "aaj", "parso", "subah", "shaam", "sham", "dopahar", "mera", "meri",
    "mujhe", "mujhko", "kripya", "bhej", "bhejo", "bhejna", "karo", "kar", "hai", "hain", "ji", "theek", "thik",
    "pata", "ghar", "bhaiya", "madad", "chahiye", "kaise", "kyun", "kya", "aap", "aapka", "mat", "wapas", "paas",
    "nahin", "abhi", "baad", "mein", "se", "ko", "ka", "ki", "ke", "bola", "bolo", "dobara", "phir", "fir", "sahi",
}
TANGLISH_WORDS = {
    "naan", "enakku", "illai", "illa", "venda", "vendam", "aama", "aam", "sari", "naalai", "nalai", "inniku",
    "indru", "ungal", "vanakkam", "eppo", "kaalai", "kalai", "maalai", "malai", "madhiyam", "veetuku", "veetu",
    "pannunga", "pannala", "venum", "irukku", "illaye", "thirumba", "anuppunga", "nandri",
}
EN_WORDS = {"the", "is", "i", "my", "please", "not", "can", "you", "your", "to", "at", "for", "this", "want",
            "need", "order", "deliver", "delivery", "tomorrow", "today", "morning", "evening", "afternoon",
            "address", "didn't", "dont", "don't", "have", "was", "will", "it", "me", "send", "call"}


def detect_language(text: str, current: str = "en") -> str:
    """Script first (Tamil / Devanagari), then Roman-script markers. Short neutral replies keep `current`."""
    if re.search(r"[\u0B80-\u0BFF]", text):
        return "ta"
    if re.search(r"[\u0900-\u097F]", text):
        return "hi"
    words = set(re.findall(r"[a-z']+", text.lower()))
    ta = len(words & TANGLISH_WORDS)
    hg = len(words & HINGLISH_WORDS)
    en = len(words & EN_WORDS)
    if ta and ta >= hg:
        return "ta"
    if hg >= 2 or (hg >= 1 and en == 0):
        return "hinglish"
    if en >= 2 and hg == 0:
        return "en"
    return current
