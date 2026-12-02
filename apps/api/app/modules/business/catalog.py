"""Fixed lists used in onboarding. Codes are stored; labels are shown to people.

Each industry suggests sensible marketing goals and channels as a starting point.
"""

OBJECTIVES = {
    "brand_awareness": "Get known by more people",
    "lead_generation": "Get more enquiries and leads",
    "sales": "Sell more",
    "customer_retention": "Keep customers coming back",
    "launch": "Launch a new product or service",
    "website_traffic": "Get more website visitors",
    "community": "Build an engaged community",
    "reputation": "Improve reviews and reputation",
}

CHANNELS = {
    "instagram": "Instagram",
    "facebook": "Facebook",
    "tiktok": "TikTok",
    "linkedin": "LinkedIn",
    "youtube": "YouTube",
    "x": "X (Twitter)",
    "whatsapp": "WhatsApp",
    "email": "Email",
    "website_seo": "Website and search (SEO)",
    "google_ads": "Google Ads",
    "meta_ads": "Facebook / Instagram ads",
    "events": "Events",
    "print_outdoor": "Print and outdoor",
    "radio_tv": "Radio and TV",
}

INDUSTRIES: dict[str, dict] = {
    "food_restaurants": {
        "label": "Food and restaurants",
        "objectives": ["brand_awareness", "sales", "customer_retention"],
        "channels": ["instagram", "tiktok", "whatsapp", "facebook"],
    },
    "fashion_beauty": {
        "label": "Fashion and beauty",
        "objectives": ["brand_awareness", "sales", "community"],
        "channels": ["instagram", "tiktok", "whatsapp", "meta_ads"],
    },
    "retail_ecommerce": {
        "label": "Retail and online shop",
        "objectives": ["sales", "website_traffic", "customer_retention"],
        "channels": ["instagram", "facebook", "meta_ads", "email", "whatsapp"],
    },
    "professional_services": {
        "label": "Professional services (law, accounting, consulting)",
        "objectives": ["lead_generation", "reputation", "brand_awareness"],
        "channels": ["linkedin", "website_seo", "email"],
    },
    "technology_software": {
        "label": "Technology and software",
        "objectives": ["lead_generation", "launch", "website_traffic"],
        "channels": ["linkedin", "x", "website_seo", "email", "google_ads"],
    },
    "real_estate": {
        "label": "Real estate",
        "objectives": ["lead_generation", "brand_awareness"],
        "channels": ["instagram", "facebook", "whatsapp", "meta_ads", "youtube"],
    },
    "health_wellness": {
        "label": "Health and wellness",
        "objectives": ["brand_awareness", "lead_generation", "reputation"],
        "channels": ["instagram", "facebook", "whatsapp", "website_seo"],
    },
    "education_training": {
        "label": "Education and training",
        "objectives": ["lead_generation", "brand_awareness", "community"],
        "channels": ["facebook", "instagram", "youtube", "whatsapp", "email"],
    },
    "hospitality_travel": {
        "label": "Hospitality and travel",
        "objectives": ["sales", "brand_awareness", "reputation"],
        "channels": ["instagram", "tiktok", "google_ads", "website_seo"],
    },
    "events_entertainment": {
        "label": "Events and entertainment",
        "objectives": ["brand_awareness", "sales", "community"],
        "channels": ["instagram", "tiktok", "x", "youtube"],
    },
    "cleaning_home_services": {
        "label": "Cleaning and home services",
        "objectives": ["lead_generation", "reputation", "customer_retention"],
        "channels": ["whatsapp", "facebook", "instagram", "google_ads"],
    },
    "finance_insurance": {
        "label": "Finance and insurance",
        "objectives": ["lead_generation", "reputation"],
        "channels": ["linkedin", "website_seo", "email", "google_ads"],
    },
    "manufacturing_b2b": {
        "label": "Manufacturing and B2B supply",
        "objectives": ["lead_generation", "brand_awareness"],
        "channels": ["linkedin", "email", "website_seo", "events"],
    },
    "nonprofit": {
        "label": "Non-profit and community",
        "objectives": ["community", "brand_awareness"],
        "channels": ["facebook", "instagram", "email", "whatsapp"],
    },
    "other": {
        "label": "Other",
        "objectives": ["brand_awareness", "lead_generation"],
        "channels": ["instagram", "facebook", "whatsapp"],
    },
}

CURRENCIES = {
    "NGN": "Naira (₦)",
    "USD": "US dollar ($)",
    "GBP": "Pound (£)",
    "EUR": "Euro (€)",
    "GHS": "Cedi (₵)",
    "KES": "Kenyan shilling",
    "ZAR": "Rand (R)",
}

TONE_TRAITS = [
    "friendly",
    "professional",
    "playful",
    "bold",
    "warm",
    "expert",
    "calm",
    "luxurious",
    "simple",
    "inspiring",
    "witty",
    "caring",
]


def catalog() -> dict:
    return {
        "industries": [
            {
                "code": k,
                "label": v["label"],
                "suggested_objectives": v["objectives"],
                "suggested_channels": v["channels"],
            }
            for k, v in INDUSTRIES.items()
        ],
        "objectives": [{"code": k, "label": v} for k, v in OBJECTIVES.items()],
        "channels": [{"code": k, "label": v} for k, v in CHANNELS.items()],
        "currencies": [{"code": k, "label": v} for k, v in CURRENCIES.items()],
        "tone_traits": TONE_TRAITS,
    }
