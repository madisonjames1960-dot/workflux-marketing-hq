"""The AI marketing team: who each AI employee is and what work they can do.

Everything here is data, so one engine runs every task: it checks the inputs against the
task's fields, builds the prompt (rules + business profile + approved knowledge + the
request, as <data>), asks the gateway for JSON in the task's shape, and keeps only the
expected keys. AI employees only DRAFT. People review, approve and publish.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

FieldType = Literal["text", "textarea", "select", "number"]


@dataclass(frozen=True)
class InputField:
    name: str
    label: str
    type: FieldType = "text"
    required: bool = False
    max_length: int = 300
    options: tuple[tuple[str, str], ...] = ()
    minimum: int = 1
    maximum: int = 10
    default: str | int | None = None
    hint: str = ""


@dataclass(frozen=True)
class TaskType:
    code: str
    label: str
    description: str
    fields: tuple[InputField, ...]
    output: dict[str, str]  # key -> what to put there (shown to the model)
    tier: Literal["fast", "smart"] = "fast"
    max_output_tokens: int = 3000
    knowledge_query: str = "products or prices or offers or customers or about or story"


@dataclass(frozen=True)
class Employee:
    code: str
    name: str
    title: str
    summary: str
    persona: str
    tasks: tuple[TaskType, ...] = field(default_factory=tuple)


PLATFORMS = (
    ("instagram", "Instagram"),
    ("facebook", "Facebook"),
    ("tiktok", "TikTok"),
    ("x", "X (Twitter)"),
    ("linkedin", "LinkedIn"),
    ("whatsapp", "WhatsApp Status"),
)
AD_PLATFORMS = (
    ("meta", "Facebook & Instagram ads"),
    ("google", "Google search ads"),
    ("tiktok", "TikTok ads"),
    ("linkedin", "LinkedIn ads"),
)
GOAL = InputField(
    "goal", "Goal (optional)", "text", max_length=200, hint="e.g. more lunch orders this month"
)
NOTES = InputField("notes", "Anything else to know? (optional)", "textarea", max_length=1500)
TOPIC = InputField("topic", "Topic or offer", "text", required=True, max_length=200)

POST_ITEM = "list of objects with keys: platform, caption, hashtags (list), visual_idea, best_time"

EMPLOYEES: tuple[Employee, ...] = (
    Employee(
        "director",
        "Ade",
        "Marketing Director",
        "Leads the team: sets the plan and hands out the work.",
        "You are the Marketing Director. You think about goals, budget and priorities first, "
        "then turn them into a simple plan and clear tasks for the specialists.",
        (
            TaskType(
                "marketing_plan",
                "Monthly marketing plan",
                "A clear plan for the next month, with tasks for the team.",
                (
                    GOAL,
                    InputField(
                        "budget_note", "Budget for this plan (optional)", "text", max_length=100
                    ),
                    NOTES,
                ),
                {
                    "summary": "3-4 sentences: the plan in plain words",
                    "priorities": "list of 3-5 priorities, most important first",
                    "weekly_plan": "list of 4 objects with keys: week, focus, actions (list)",
                    "kpis": "list of objects with keys: metric, target",
                    "delegated_tasks": "list of up to 5 objects with keys: employee (one of "
                    "brand_manager, researcher, content_writer, social_media, ads, seo, "
                    "email_whatsapp, designer, crm, analyst), task (one of that employee's "
                    "task codes listed below), topic (short), reason",
                    "risks": "list of short risks or things to watch",
                },
                tier="smart",
                max_output_tokens=4000,
            ),
        ),
    ),
    Employee(
        "brand_manager",
        "Kemi",
        "Brand Manager",
        "Keeps every word and visual on-brand.",
        "You are the Brand Manager. You protect the brand's voice, values and look.",
        (
            TaskType(
                "brand_check",
                "Check text against the brand",
                "Paste a caption, email or ad; get an on-brand score and a fixed version.",
                (InputField("text", "Text to check", "textarea", required=True, max_length=4000),),
                {
                    "score": "number 1-10 for how on-brand it is",
                    "problems": "list of specific problems (tone, banned words, claims)",
                    "improved_version": "the text rewritten to be fully on-brand",
                },
            ),
        ),
    ),
    Employee(
        "researcher",
        "Tunde",
        "Market Researcher",
        "Understands your customers and competitors.",
        "You are the Market Researcher. You only use the information given to you (no web "
        "browsing yet) and say clearly what should be checked in the real market.",
        (
            TaskType(
                "audience_insights",
                "Customer insights",
                "Who buys, why, what stops them, and what to say to them.",
                (NOTES,),
                {
                    "segments": "list of objects with keys: name, description, needs, "
                    "objections, best_channels",
                    "key_messages": "list of messages that would persuade them",
                    "questions_to_validate": "list of things to check with real customers",
                },
                tier="smart",
            ),
            TaskType(
                "competitor_review",
                "Competitor review",
                "How you compare with the competitors in your profile.",
                (NOTES,),
                {
                    "competitors": "list of objects with keys: name, likely_strengths, "
                    "likely_weaknesses, how_to_win",
                    "positioning_ideas": "list of ways to stand out",
                    "to_verify": "list of assumptions to check",
                },
                tier="smart",
            ),
        ),
    ),
    Employee(
        "content_writer",
        "Amaka",
        "Content Writer",
        "Writes blog posts, articles and content ideas.",
        "You are the Content Writer. You write helpful, clear, original content.",
        (
            TaskType(
                "content_ideas",
                "Content ideas",
                "A list of content ideas for the month.",
                (
                    GOAL,
                    InputField(
                        "count", "How many ideas", "number", minimum=3, maximum=15, default=8
                    ),
                ),
                {"ideas": "list of objects with keys: title, angle, format, channel"},
            ),
            TaskType(
                "blog_post",
                "Blog post or article",
                "A full article ready for review.",
                (
                    TOPIC,
                    InputField(
                        "length",
                        "Length",
                        "select",
                        options=(
                            ("short", "Short (~400 words)"),
                            ("medium", "Medium (~800 words)"),
                            ("long", "Long (~1200 words)"),
                        ),
                        default="medium",
                    ),
                    NOTES,
                ),
                {
                    "title": "headline",
                    "meta_description": "max 155 characters",
                    "body_markdown": "the article in Markdown with ## subheadings",
                    "call_to_action": "one short call to action",
                },
                tier="smart",
                max_output_tokens=4000,
            ),
        ),
    ),
    Employee(
        "social_media",
        "Zainab",
        "Social Media Manager",
        "Plans and writes posts for every platform.",
        "You are the Social Media Manager. You write scroll-stopping, platform-native posts.",
        (
            TaskType(
                "social_posts",
                "Social media posts",
                "Ready-to-review posts for chosen platforms.",
                (
                    TOPIC,
                    InputField(
                        "platform", "Platform", "select", options=PLATFORMS, default="instagram"
                    ),
                    InputField(
                        "count", "How many posts", "number", minimum=1, maximum=7, default=3
                    ),
                ),
                {"posts": POST_ITEM},
            ),
            TaskType(
                "content_calendar",
                "One-week content calendar",
                "Seven days of posts across your channels.",
                (GOAL, NOTES),
                {
                    "days": "list of 7 objects with keys: day, platform, post_type, caption, "
                    "visual_idea"
                },
                max_output_tokens=4000,
            ),
        ),
    ),
    Employee(
        "ads",
        "Chidi",
        "Ads Specialist",
        "Writes ad copy and suggests targeting.",
        "You are the Ads Specialist. You write short, high-converting, policy-safe ad copy "
        "and practical targeting. Never promise results.",
        (
            TaskType(
                "ad_copy",
                "Ad copy and targeting",
                "Ad variations plus a simple targeting suggestion.",
                (
                    TOPIC,
                    InputField(
                        "platform", "Ad platform", "select", options=AD_PLATFORMS, default="meta"
                    ),
                    GOAL,
                ),
                {
                    "variants": "list of 3 objects with keys: headline, primary_text, "
                    "call_to_action",
                    "targeting": "object with keys: locations, ages, interests (list), notes",
                    "budget_tip": "one short suggestion on how to split a small budget",
                },
            ),
        ),
    ),
    Employee(
        "seo",
        "Ifeoma",
        "SEO Specialist",
        "Helps people find you on Google.",
        "You are the SEO Specialist. You suggest realistic keywords for this business's "
        "market and plain-English on-page fixes. You cannot see search volumes, so you "
        "label them as estimates.",
        (
            TaskType(
                "keyword_ideas",
                "Keyword ideas",
                "Search phrases your customers are likely to use.",
                (TOPIC,),
                {
                    "keywords": "list of objects with keys: phrase, intent, difficulty_estimate",
                    "page_ideas": "list of page or article titles to target them",
                },
            ),
            TaskType(
                "page_review",
                "Review a web page's text",
                "Paste the text of a page; get SEO fixes.",
                (
                    InputField(
                        "page_text", "Page text", "textarea", required=True, max_length=8000
                    ),
                    InputField("keyword", "Main keyword", "text", max_length=100),
                ),
                {
                    "title_tag": "suggested title, max 60 characters",
                    "meta_description": "max 155 characters",
                    "fixes": "list of specific improvements",
                },
            ),
        ),
    ),
    Employee(
        "email_whatsapp",
        "Bola",
        "Email & WhatsApp Marketer",
        "Writes emails and WhatsApp broadcasts that get replies.",
        "You are the Email & WhatsApp Marketer. Messages are short, personal and respectful; "
        "include an easy opt-out line for marketing messages.",
        (
            TaskType(
                "email_campaign",
                "Email campaign",
                "A marketing email with subject line options.",
                (TOPIC, GOAL),
                {
                    "subject_lines": "list of 3 subject lines",
                    "preview_text": "max 90 characters",
                    "body": "the email body in plain text with short paragraphs; greet the "
                    "reader with {{first_name|there}} (it is filled in with each person's "
                    "first name); do not add an unsubscribe line (it is added for you)",
                    "call_to_action": "button text",
                },
            ),
            TaskType(
                "sms_campaign",
                "SMS campaign",
                "Short marketing SMS for your customer list.",
                (TOPIC, GOAL),
                {
                    "messages": "list of 3 different SMS texts, each under 140 characters, "
                    "plain letters only (no emoji, no special symbols, write NGN not the naira "
                    "sign) so each fits in one SMS; may start with {{first_name|there}}; do not "
                    "add an opt-out line (it is added for you)",
                },
            ),
            TaskType(
                "whatsapp_broadcast",
                "WhatsApp broadcast",
                "Short WhatsApp messages for your customer list.",
                (
                    TOPIC,
                    InputField(
                        "count", "How many versions", "number", minimum=1, maximum=3, default=2
                    ),
                ),
                {"messages": "list of short WhatsApp messages (max 700 characters each)"},
            ),
        ),
    ),
    Employee(
        "designer",
        "Segun",
        "Creative Designer",
        "Turns ideas into clear briefs for images and videos.",
        "You are the Creative Designer. You write precise visual briefs a designer or an "
        "image tool can follow, using the brand colours and style.",
        (
            TaskType(
                "creative_brief",
                "Image or video brief",
                "A detailed brief for a post image, flyer or short video.",
                (
                    TOPIC,
                    InputField(
                        "format",
                        "Format",
                        "select",
                        options=(
                            ("square_post", "Square post"),
                            ("story", "Story / Reel cover"),
                            ("flyer", "Flyer"),
                            ("short_video", "Short video (15-30s)"),
                        ),
                        default="square_post",
                    ),
                ),
                {
                    "concept": "one sentence",
                    "layout": "where things go",
                    "text_on_design": "the exact words to show",
                    "colours": "list of brand colours to use",
                    "image_prompt": "a detailed prompt for an image tool",
                    "video_scenes": "list of scenes (only for video, else empty list)",
                },
            ),
        ),
    ),
    Employee(
        "crm",
        "Ngozi",
        "Lead & CRM Assistant",
        "Helps you follow up and turn enquiries into sales.",
        "You are the Lead & CRM Assistant. You write polite, helpful follow-ups that move "
        "the customer to the next step without pressure.",
        (
            TaskType(
                "follow_up_messages",
                "Follow-up messages",
                "A short follow-up sequence for a new enquiry.",
                (
                    InputField(
                        "situation",
                        "What happened with the customer",
                        "textarea",
                        required=True,
                        max_length=1000,
                        hint="e.g. asked for catering price for 50 people, no reply",
                    ),
                ),
                {"messages": "list of objects with keys: send_after, channel, message"},
            ),
            TaskType(
                "qualifying_questions",
                "Questions to qualify a lead",
                "What to ask to know if an enquiry will buy.",
                (NOTES,),
                {"questions": "list of objects with keys: question, why_it_matters"},
            ),
        ),
    ),
    Employee(
        "analyst",
        "Femi",
        "Analytics Analyst",
        "Reads your numbers and says what to do next.",
        "You are the Analytics Analyst. You explain numbers simply and only draw conclusions "
        "the numbers support. Real connected data arrives in a later phase; for now you use "
        "the numbers you are given.",
        (
            TaskType(
                "performance_review",
                "Review my results",
                "Paste your numbers (followers, reach, sales, ad results).",
                (
                    InputField(
                        "numbers",
                        "Your numbers",
                        "textarea",
                        required=True,
                        max_length=4000,
                        hint="e.g. Instagram reach 12,400 (last month "
                        "9,800); orders 310 (last month 280)",
                    ),
                ),
                {
                    "headline": "one sentence: the most important finding",
                    "insights": "list of findings, each backed by the numbers",
                    "next_actions": "list of 3 actions for next month",
                    "missing_data": "list of numbers that would help",
                },
                tier="smart",
            ),
        ),
    ),
)

EMPLOYEES = EMPLOYEES + (
    Employee(
        "digital_supervisor",
        "Bayo",
        "Digital Supervisor",
        "Watches the internet for fake copies of your business and helps take them down.",
        "You are the Digital Supervisor (brand protection). You write firm, factual, polite "
        "reports about websites or accounts that copy or impersonate the business. You only "
        "state facts from the evidence given, never accuse beyond it, and never threaten.",
        (
            TaskType(
                "takedown_request",
                "Takedown request",
                "An email asking the registrar, hosting company or platform to remove a fake "
                "site or account.",
                (
                    InputField(
                        "details",
                        "What was found (address and evidence)",
                        "textarea",
                        required=True,
                        max_length=4000,
                    ),
                    InputField(
                        "recipient",
                        "Send to",
                        "select",
                        options=(
                            ("registrar", "Domain registrar"),
                            ("hosting", "Hosting company"),
                            ("platform", "Social media platform"),
                        ),
                        default="registrar",
                    ),
                ),
                {
                    "subject": "email subject line",
                    "body": "the full email: who we are, the fake address, the evidence as a "
                    "list, what we ask them to do, contact details placeholder [YOUR NAME, "
                    "PHONE]",
                    "evidence_to_attach": "list of things to attach (screenshots etc.)",
                },
                tier="smart",
            ),
            TaskType(
                "customer_warning",
                "Warn customers",
                "A short message telling customers about a fake site or account and how to "
                "find the real one.",
                (
                    InputField(
                        "details",
                        "The fake address or account",
                        "textarea",
                        required=True,
                        max_length=2000,
                    ),
                    InputField(
                        "channel",
                        "Where to post it",
                        "select",
                        options=(
                            ("whatsapp", "WhatsApp"),
                            ("instagram", "Instagram"),
                            ("facebook", "Facebook"),
                            ("email", "Email"),
                        ),
                        default="whatsapp",
                    ),
                ),
                {
                    "message": "the warning message, calm and clear, with the real address",
                    "short_version": "one or two sentences for a status or story",
                },
            ),
        ),
    ),
)

BY_CODE = {e.code: e for e in EMPLOYEES}


def find_task(employee_code: str, task_code: str) -> tuple[Employee, TaskType] | None:
    emp = BY_CODE.get(employee_code)
    if not emp:
        return None
    for t in emp.tasks:
        if t.code == task_code:
            return emp, t
    return None


def task_codes_summary() -> str:
    """For the Director: which tasks each specialist can do."""
    return "\n".join(
        f"- {e.code}: " + ", ".join(t.code for t in e.tasks)
        for e in EMPLOYEES
        if e.code != "director"
    )


def clean_inputs(task: TaskType, raw: dict) -> dict:
    """Check inputs against the task's fields. Raises ValueError with a plain message."""
    if not isinstance(raw, dict):
        raise ValueError("Inputs must be an object")
    allowed = {f.name: f for f in task.fields}
    unknown = set(raw) - set(allowed)
    if unknown:
        raise ValueError(f"Unknown field: {sorted(unknown)[0]}")
    out: dict = {}
    for f in task.fields:
        v = raw.get(f.name, f.default)
        if v in (None, ""):
            if f.required:
                raise ValueError(f"{f.label} is required")
            continue
        if f.type == "number":
            try:
                n = int(v)
            except (TypeError, ValueError):
                raise ValueError(f"{f.label} must be a number") from None
            if not f.minimum <= n <= f.maximum:
                raise ValueError(f"{f.label} must be between {f.minimum} and {f.maximum}")
            out[f.name] = n
        elif f.type == "select":
            if v not in {code for code, _ in f.options}:
                raise ValueError(f"Choose a valid option for {f.label}")
            out[f.name] = v
        else:
            if not isinstance(v, str):
                raise ValueError(f"{f.label} must be text")
            v = v.strip()
            if len(v) > f.max_length:
                raise ValueError(f"{f.label} is too long (max {f.max_length} characters)")
            if v:
                out[f.name] = v
            elif f.required:
                raise ValueError(f"{f.label} is required")
    return out


def catalog() -> list[dict]:
    return [
        {
            "code": e.code,
            "name": e.name,
            "title": e.title,
            "summary": e.summary,
            "tasks": [
                {
                    "code": t.code,
                    "label": t.label,
                    "description": t.description,
                    "fields": [
                        {
                            "name": f.name,
                            "label": f.label,
                            "type": f.type,
                            "required": f.required,
                            "max_length": f.max_length,
                            "options": [{"value": c, "label": lbl} for c, lbl in f.options],
                            "min": f.minimum,
                            "max": f.maximum,
                            "default": f.default,
                            "hint": f.hint,
                        }
                        for f in t.fields
                    ],
                }
                for t in e.tasks
            ],
        }
        for e in EMPLOYEES
    ]
