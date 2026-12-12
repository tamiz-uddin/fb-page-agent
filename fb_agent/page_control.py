"""Full control of the Page from the dashboard: profile, posts, comments and insights.

Endpoints follow Meta's Graph API reference (checked 11 December 2026, v27.0 docs):
- Profile:  GET/POST /{page-id}                 (about max 100 characters; hours as {"mon_1_open": "09:00", ...})
- Posts:    GET /{page-id}/published_posts, GET /{page-id}/scheduled_posts,
            POST /{post-id} (edit: only posts made by this app), DELETE /{post-id}
- Comments: GET /{post-id}/comments, POST /{comment-id}/comments (reply),
            POST /{comment-id} is_hidden, DELETE /{comment-id}
- Insights: GET /{page-id}/insights and /{post-id}/insights. Meta only provides insights for
            Pages with 100+ likes. page_fans / page_impressions are retired (verified: rejected).
Permissions: pages_show_list, pages_read_engagement, pages_read_user_content, pages_manage_posts,
pages_manage_engagement, pages_manage_metadata, read_insights.
"""
import re
import time

from config import settings
from fb_client import GraphError, page_call

P = lambda: settings.page_id  # noqa: E731

PROFILE_FIELDS = ("name,about,description,phone,website,emails,hours,single_line_address,category,"
                  "fan_count,followers_count,link,username,picture.type(large){url},cover{source}")
EDITABLE = ("about", "description", "phone", "website", "emails", "hours")
DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
_HHMM = re.compile(r"^([01]\d|2[0-4]):[0-5]\d$")

POST_FIELDS = ("id,message,created_time,permalink_url,full_picture,status_type,is_published,"
               "shares,comments.summary(true).limit(0),reactions.summary(true).limit(0)")
COMMENT_FIELDS = ("id,from{id,name},message,created_time,is_hidden,can_hide,can_remove,can_comment,"
                  "like_count,comment_count,permalink_url,parent{id}")

PAGE_METRICS = {
    "views": "page_media_view",
    "reach": "page_total_media_view_unique",
    "profile_views": "page_views_total",
    "engagements": "page_post_engagements",
    "new_follows": "page_daily_follows_unique",
    "unfollows": "page_daily_unfollows_unique",
    "reactions": "page_actions_post_reactions_total",
    "video_views": "page_video_views",
}
POST_METRICS = ("post_media_view", "post_total_media_view_unique", "post_clicks", "post_reactions_by_type_total")


class ControlError(ValueError):
    pass


def _sub(data: dict, key: str) -> dict:
    value = data.get(key)
    return value if isinstance(value, dict) else {}


def profile() -> dict:
    data = page_call("GET", P(), {"fields": PROFILE_FIELDS})
    return {
        "id": data.get("id"), "name": data.get("name"), "username": data.get("username"), "link": data.get("link"),
        "category": data.get("category"), "about": data.get("about", ""), "description": data.get("description", ""),
        "phone": data.get("phone", ""), "website": data.get("website", ""), "emails": data.get("emails", []),
        "hours": data.get("hours", {}), "address": data.get("single_line_address", ""),
        "followers": data.get("followers_count"), "likes": data.get("fan_count"),
        "picture": _sub(_sub(data, "picture"), "data").get("url"),
        "cover": _sub(data, "cover").get("source"),
    }


def _check_hours(hours: dict) -> dict:
    clean = {}
    for key, value in hours.items():
        parts = key.split("_")
        if (len(parts) != 3 or parts[0] not in DAYS or parts[1] not in ("1", "2")
                or parts[2] not in ("open", "close") or not _HHMM.match(str(value))):
            raise ControlError(f"Opening hours: {key} must look like mon_1_open = 09:00")
        clean[key] = str(value)
    return clean


def update_profile(values: dict) -> dict:
    import json

    body = {}
    for key in EDITABLE:
        if key not in values or values[key] is None:
            continue
        value = values[key]
        if key == "about":
            value = str(value).strip()
            if len(value) > 100:
                raise ControlError("The short description (about) can be at most 100 characters.")
        if key == "website" and value and not re.match(r"^https?://", str(value)):
            raise ControlError("The website must start with http:// or https://")
        if key == "emails":
            if not isinstance(value, (list, tuple)):
                raise ControlError("Emails must be a list.")
            value = json.dumps([str(e).strip() for e in value if str(e).strip()][:5])
        if key == "hours":
            if not isinstance(value, dict):
                raise ControlError("Opening hours must be an object like {\"mon_1_open\": \"09:00\"}.")
            value = json.dumps(_check_hours(value))
        body[key] = value
    if not body:
        raise ControlError("Nothing to change.")
    page_call("POST", P(), body)
    return profile()


def _post_out(p: dict) -> dict:
    return {
        "id": p["id"], "message": p.get("message", ""), "created_time": p.get("created_time"),
        "permalink_url": p.get("permalink_url"), "picture": p.get("full_picture"),
        "type": p.get("status_type"), "published": p.get("is_published", True),
        "shares": _sub(p, "shares").get("count", 0),
        "comments": _sub(_sub(p, "comments"), "summary").get("total_count", 0),
        "reactions": _sub(_sub(p, "reactions"), "summary").get("total_count", 0),
        "scheduled_for": p.get("scheduled_publish_time"),
    }


def posts(after: str | None = None, limit: int = 20) -> dict:
    params = {"fields": POST_FIELDS, "limit": max(1, min(limit, 50))}
    if after:
        params["after"] = after
    data = page_call("GET", f"{P()}/published_posts", params)
    paging = _sub(data, "paging")
    return {"posts": [_post_out(p) for p in data.get("data") or [] if isinstance(p, dict) and p.get("id")],
            "next": _sub(paging, "cursors").get("after") if paging.get("next") else None}


def scheduled_posts() -> list[dict]:
    data = page_call("GET", f"{P()}/scheduled_posts",
                     {"fields": "id,message,created_time,scheduled_publish_time,permalink_url,full_picture"})
    return [_post_out(p) for p in data.get("data") or [] if isinstance(p, dict) and p.get("id")]


def _own_post(post_id: str) -> str:
    """Post ids look like <page-id>_<n>: refuse ids of other Pages' posts."""
    if not re.fullmatch(r"\d+_\d+", post_id) or not post_id.startswith(f"{P()}_"):
        raise ControlError("That is not a post of this Page.")
    return post_id


def edit_post(post_id: str, message: str) -> dict:
    message = message.strip()
    if not message:
        raise ControlError("The post text cannot be empty.")
    page_call("POST", _own_post(post_id), {"message": message[:60000]})
    return {"id": post_id, "message": message}


def delete_post(post_id: str) -> None:
    page_call("DELETE", _own_post(post_id))


def _comment_out(c: dict) -> dict:
    return {
        "id": c["id"], "message": c.get("message", ""), "created_time": c.get("created_time"),
        "from": {"id": _sub(c, "from").get("id"), "name": _sub(c, "from").get("name")},
        "is_page": _sub(c, "from").get("id") == P(),
        "hidden": bool(c.get("is_hidden")), "can_hide": bool(c.get("can_hide")),
        "can_remove": bool(c.get("can_remove")), "can_reply": bool(c.get("can_comment", True)),
        "likes": c.get("like_count", 0), "replies": c.get("comment_count", 0),
        "parent_id": _sub(c, "parent").get("id"), "permalink_url": c.get("permalink_url"),
    }


def comments(post_id: str, after: str | None = None) -> dict:
    params = {"fields": COMMENT_FIELDS, "filter": "stream", "order": "reverse_chronological", "limit": 50}
    if after:
        params["after"] = after
    data = page_call("GET", f"{_own_post(post_id)}/comments", params)
    paging = _sub(data, "paging")
    return {"comments": [_comment_out(c) for c in data.get("data") or [] if isinstance(c, dict) and c.get("id")],
            "next": _sub(paging, "cursors").get("after") if paging.get("next") else None}


def _comment_id(comment_id: str) -> str:
    if not re.fullmatch(r"\d+_\d+", comment_id):
        raise ControlError("Invalid comment id.")
    return comment_id


def reply_comment(comment_id: str, message: str) -> dict:
    message = message.strip()
    if not message:
        raise ControlError("The reply cannot be empty.")
    out = page_call("POST", f"{_comment_id(comment_id)}/comments", {"message": message[:8000]})
    return {"id": out.get("id"), "message": message}


def hide_comment(comment_id: str, hidden: bool) -> None:
    page_call("POST", _comment_id(comment_id), {"is_hidden": "true" if hidden else "false"})


def delete_comment(comment_id: str) -> None:
    page_call("DELETE", _comment_id(comment_id))


def insights(days: int = 28) -> dict:
    days = max(7, min(days, 90))  # Meta allows at most 90 days per request
    until = int(time.time())
    since = until - days * 86400
    out: dict[str, dict] = {}
    for key, metric in PAGE_METRICS.items():
        try:
            data = page_call("GET", f"{P()}/insights", {"metric": metric, "period": "day",
                                                        "since": since, "until": until})
        except GraphError:
            continue  # one retired or unavailable metric must not break the rest
        series = []
        for block in data.get("data") or []:
            if not isinstance(block, dict):
                continue
            for v in block.get("values") or []:
                if not isinstance(v, dict):
                    continue
                value = v.get("value")
                if isinstance(value, dict):
                    value = sum(x for x in value.values() if isinstance(x, (int, float)))
                series.append({"date": (v.get("end_time") or "")[:10], "value": value or 0})
        if series:
            out[key] = {"total": sum(p["value"] for p in series), "series": series}
    page = page_call("GET", P(), {"fields": "followers_count,fan_count"})
    return {"days": days, "metrics": out, "followers": page.get("followers_count"), "likes": page.get("fan_count"),
            "available": bool(out),
            "note": None if out else "Meta provides Page insights only for Pages with 100 or more likes, and "
                                     "data can take a day or two to appear."}


def post_insights(post_id: str) -> dict:
    try:
        data = page_call("GET", f"{_own_post(post_id)}/insights", {"metric": ",".join(POST_METRICS)})
    except GraphError as exc:
        return {"metrics": {}, "note": str(exc)}
    metrics = {}
    for block in data.get("data") or []:
        if not isinstance(block, dict):
            continue
        values = block.get("values") or [{}]
        value = values[0].get("value") if isinstance(values[0], dict) else None
        metrics[block.get("name")] = value
    return {"metrics": metrics, "note": None if metrics else "No insights for this post yet."}
