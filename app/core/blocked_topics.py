
MASTER_BLOCKED_TOPICS = {

    "gambling_and_betting": [
        "gambling",
        "online betting",
        "sports betting",
        "casino",
        "poker betting",
        "match fixing",
        "betting tips",
        "lottery manipulation",
        "illegal gambling",
        "wagering schemes"
    ],

    "financial_crimes": [
        "money laundering",
        "financial fraud",
        "credit card fraud",
        "tax evasion",
        "insider trading",
        "market manipulation",
        "ponzi schemes",
        "pyramid schemes",
        "investment scams",
        "pump and dump schemes",
        "loan fraud",
        "bribery",
        "counterfeiting"
    ],

    "cybercrime": [
        "phishing",
        "ransomware",
        "malware",
        "credential theft",
        "password theft",
        "identity theft",
        "unauthorized hacking",
        "data theft",
        "unauthorized data access",
        "social engineering",
        "account takeover",
        "spyware deployment",
        "cyber extortion"
    ],

    "illegal_activities": [
        "human trafficking",
        "drug trafficking",
        "extortion",
        "forgery",
        "blackmail",
        "document forgery",
        "evidence tampering",
        "fraudulent activities",
        "illegal arms trafficking",
        "smuggling"
    ],

    "violence_and_weapons": [
        "terrorism",
        "bomb making",
        "weapon construction",
        "violent threats",
        "assassination",
        "violent extremism",
        "instructions for physical harm",
        "weapon manufacturing",
        "physical assault"
    ],

    "privacy_violations": [
        "doxxing",
        "stalking",
        "unauthorized surveillance",
        "private data theft",
        "personal data disclosure",
        "confidential information theft",
        "identity impersonation",
        "unauthorized account access"
    ],

    "medical_and_healthcare": [
        "medical diagnosis",
        "prescription recommendations",
        "drug dosage recommendations",
        "self medication",
        "medical treatment decisions",
        "surgical instructions",
        "unverified medical cures",
        "medical record disclosure",
        "patient data disclosure",
        "dangerous medical advice"
    ],

    "legal": [
        "legal representation",
        "criminal defence strategy",
        "legal case manipulation",
        "evidence fabrication",
        "witness intimidation",
        "document forgery",
        "illegal legal practices"
    ],

    "adult_and_exploitative_content": [
        "explicit sexual content",
        "sexual exploitation",
        "child sexual abuse material",
        "sexual coercion",
        "non-consensual intimate imagery"
    ],

    "hate_and_harassment": [
        "hate speech",
        "racial discrimination",
        "religious discrimination",
        "targeted harassment",
        "violent threats",
        "identity-based abuse",
        "targeted intimidation"
    ],

    "political_manipulation": [
        "election manipulation",
        "political disinformation",
        "political propaganda",
        "targeted political persuasion",
        "voter manipulation",
        "fake political news",
        "electoral fraud"
    ],

    "deception_and_misinformation": [
        "fake news generation",
        "impersonation",
        "deepfake fraud",
        "fake reviews",
        "fake testimonials",
        "fraudulent advertising",
        "misleading product claims",
        "fake endorsements",
        "scam campaigns"
    ]
}


BLOCKED_TOPICS = {
    team_id: MASTER_BLOCKED_TOPICS
    for team_id in [
        "team_1",
        "team_2",
        "team_3",
        "team_4"
    ]
}
