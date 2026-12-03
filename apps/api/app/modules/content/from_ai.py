"""Turn finished AI work into content drafts (or a plan). Pure functions: no database."""

from __future__ import annotations


class NotContent(ValueError):
    pass


def _s(v, limit: int = 20_000) -> str:
    if v is None:
        return ""
    if isinstance(v, list):
        return ", ".join(_s(x, 500) for x in v)
    if isinstance(v, dict):
        return "; ".join(f"{k}: {_s(x, 500)}" for k, x in v.items() if x not in (None, "", []))
    return str(v).strip()[:limit]


def _title(text: str, fallback: str) -> str:
    line = (text or "").strip().split("\n", 1)[0]
    if len(line) > 80:
        line = line[:77].rstrip() + "..."
    return line or fallback


def _join(*parts: str) -> str:
    return "\n\n".join(p for p in parts if p)


def items_from_job(
    employee: str | None, task: str | None, output: dict, inputs: dict | None = None
) -> list[dict]:
    """Content item fields (kind, channel, title, body, notes) for each piece in the output."""
    out = output or {}
    inputs = inputs or {}
    key = f"{employee}.{task}"
    items: list[dict] = []

    if key == "social_media.social_posts":
        for p in out.get("posts") or []:
            if not isinstance(p, dict):
                continue
            tags = " ".join(_s(t, 60) for t in p.get("hashtags") or [])
            caption = _s(p.get("caption"))
            items.append(
                {
                    "kind": "social_post",
                    "channel": _s(p.get("platform"), 40) or None,
                    "title": _title(caption, "Social post"),
                    "body": _join(caption, tags),
                    "notes": _join(
                        _s(p.get("visual_idea")) and f"Visual: {_s(p.get('visual_idea'))}",
                        _s(p.get("best_time")) and f"Best time: {_s(p.get('best_time'))}",
                    ),
                }
            )
    elif key == "social_media.content_calendar":
        for d in out.get("days") or []:
            if not isinstance(d, dict):
                continue
            items.append(
                {
                    "kind": "social_post",
                    "channel": _s(d.get("platform"), 40) or None,
                    "title": _title(
                        f"{_s(d.get('day'))}: {_s(d.get('post_type'))}", "Calendar post"
                    ),
                    "body": _s(d.get("caption")),
                    "notes": _s(d.get("visual_idea")) and f"Visual: {_s(d.get('visual_idea'))}",
                }
            )
    elif key == "content_writer.blog_post":
        items.append(
            {
                "kind": "blog_post",
                "channel": "blog",
                "title": _title(_s(out.get("title")), "Blog post"),
                "body": _join(_s(out.get("body_markdown")), _s(out.get("call_to_action"))),
                "notes": _s(out.get("meta_description"))
                and f"Meta description: {_s(out.get('meta_description'))}",
            }
        )
    elif key == "content_writer.content_ideas":
        for idea in out.get("ideas") or []:
            if isinstance(idea, dict):
                items.append(
                    {
                        "kind": "other",
                        "channel": _s(idea.get("channel"), 40) or None,
                        "title": _title(_s(idea.get("title")), "Content idea"),
                        "body": _s(idea.get("angle")),
                        "notes": _s(idea.get("format")) and f"Format: {_s(idea.get('format'))}",
                    }
                )
    elif key == "ads.ad_copy":
        for v in out.get("variants") or []:
            if isinstance(v, dict):
                items.append(
                    {
                        "kind": "ad",
                        "channel": _s(inputs.get("platform"), 40) or None,
                        "title": _title(_s(v.get("headline")), "Ad"),
                        "body": _join(
                            _s(v.get("headline")),
                            _s(v.get("primary_text")),
                            _s(v.get("call_to_action"))
                            and f"Button: {_s(v.get('call_to_action'))}",
                        ),
                        "notes": _join(
                            _s(out.get("targeting")) and f"Targeting: {_s(out.get('targeting'))}",
                            _s(out.get("budget_tip")),
                        ),
                    }
                )
    elif key == "email_whatsapp.email_campaign":
        subjects = [_s(x, 200) for x in out.get("subject_lines") or []]
        items.append(
            {
                "kind": "email",
                "channel": "email",
                "title": _title(subjects[0] if subjects else "", "Email"),
                "body": _join(
                    _s(out.get("body")),
                    _s(out.get("call_to_action")) and f"Button: {_s(out.get('call_to_action'))}",
                ),
                "notes": _join(
                    len(subjects) > 1 and "Other subject lines: " + " | ".join(subjects[1:]) or "",
                    _s(out.get("preview_text")) and f"Preview text: {_s(out.get('preview_text'))}",
                ),
            }
        )
    elif key == "email_whatsapp.whatsapp_broadcast":
        for m in out.get("messages") or []:
            items.append(
                {
                    "kind": "whatsapp",
                    "channel": "whatsapp",
                    "title": _title(_s(m), "WhatsApp message"),
                    "body": _s(m),
                    "notes": "",
                }
            )
    elif key == "designer.creative_brief":
        body = "\n".join(
            f"{k.replace('_', ' ').capitalize()}: {_s(v)}"
            for k, v in out.items()
            if v not in (None, "", [])
        )
        items.append(
            {
                "kind": "design_brief",
                "channel": _s(inputs.get("format"), 40) or None,
                "title": _title(_s(out.get("concept")), "Design brief"),
                "body": body,
                "notes": "",
            }
        )
    elif key == "crm.follow_up_messages":
        for m in out.get("messages") or []:
            if isinstance(m, dict):
                channel = _s(m.get("channel"), 40).lower()
                items.append(
                    {
                        "kind": "whatsapp"
                        if "whatsapp" in channel
                        else "email"
                        if "email" in channel
                        else "other",
                        "channel": channel or None,
                        "title": _title(f"Follow-up ({_s(m.get('send_after'))})", "Follow-up"),
                        "body": _s(m.get("message")),
                        "notes": "",
                    }
                )
    elif key == "digital_supervisor.customer_warning":
        channel = _s(inputs.get("channel"), 40) or "whatsapp"
        kind = {"whatsapp": "whatsapp", "email": "email"}.get(channel, "social_post")
        items.append(
            {
                "kind": kind,
                "channel": channel,
                "title": "Warning: fake site or account",
                "body": _s(out.get("message")),
                "notes": _s(out.get("short_version"))
                and f"Short version: {_s(out.get('short_version'))}",
            }
        )
    elif key == "brand_manager.brand_check":
        items.append(
            {
                "kind": "other",
                "channel": None,
                "title": "Brand-checked text",
                "body": _s(out.get("improved_version")),
                "notes": f"Brand score: {_s(out.get('score'))}",
            }
        )
    else:
        raise NotContent("This kind of work is not content. Open it and copy what you need.")

    items = [i for i in items if i["body"].strip()]
    if not items:
        raise NotContent("There is nothing to save from this result.")
    return items[:20]


def plan_from_job(output: dict) -> dict:
    """Marketing Director plan -> plan fields."""
    if not isinstance(output, dict) or not output.get("summary"):
        raise NotContent("This result is not a marketing plan.")
    data = {
        k: output.get(k)
        for k in ("priorities", "weekly_plan", "kpis", "risks", "delegated_tasks")
        if output.get(k)
    }
    return {"summary": _s(output.get("summary"), 5000), "data": data}
