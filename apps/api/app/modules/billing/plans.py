"""Marketing HQ plans and prices (the same as Workflux).

Amounts are in the smallest unit of the currency: kobo for NGN, cents for USD.
A yearly plan costs 11 months, so one month is free.
"""

TRIAL_DAYS = 14
# After a renewal charge fails, the account stays fully usable for this many days.
GRACE_DAYS = 3
CURRENCIES = ("NGN", "USD")
INTERVALS = ("monthly", "yearly")

PLANS: dict[str, dict] = {
    "starter": {
        "name": "Starter",
        "max_users": 3,
        "prices": {
            "NGN": {"monthly": 15_000_00, "yearly": 165_000_00},
            "USD": {"monthly": 15_00, "yearly": 165_00},
        },
    },
    "growth": {
        "name": "Growth",
        "max_users": 5,
        "prices": {
            "NGN": {"monthly": 25_000_00, "yearly": 275_000_00},
            "USD": {"monthly": 25_00, "yearly": 275_00},
        },
    },
    "business": {
        "name": "Business",
        "max_users": None,  # unlimited
        "prices": {
            "NGN": {"monthly": 35_000_00, "yearly": 385_000_00},
            "USD": {"monthly": 35_00, "yearly": 385_00},
        },
    },
}
