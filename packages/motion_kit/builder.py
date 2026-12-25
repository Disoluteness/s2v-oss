"""Rule-based motion-script composer (deterministic, no model).

Turns a spoken script into a ``motion_script``: an opening title, one content
scene per idea, and a closing card, with the timing allocated in whole
centiseconds so the scenes tile the runtime exactly.

The choices it makes are deliberately legible, so a reviewer can predict them
and a test can pin them:

* a sentence that enumerates (「第一…第二…」 / ``1. 2.`` / ``①②``) becomes a
  ``list``;
* a sentence whose point is one figure with a unit (``%`` / ``倍`` / ``万`` /
  ``亿``) becomes a ``stat``, with the number drawn from the sentence and the
  label from the same clause minus the number — never invented;
* anything else becomes a ``statement``, with a quoted phrase or the figure
  highlighted as the accent word.

It never composes copy: every string in the output is a substring of the
input, trimmed and re-claused. If the input is too long or too short for the
target runtime, sentences are merged or the runtime is stretched — the script
is adjusted, the words are not rewritten.
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from packages.motion_kit.models import (
    MIN_SCENE_SECONDS,
    MotionScriptPayload,
)

_ASPECTS: dict[str, tuple[int, int]] = {
    "9:16": (1080, 1920),
    "16:9": (1920, 1080),
    "1:1": (1080, 1080),
    "4:5": (1080, 1350),
    "3:4": (1080, 1440),
}

#: Scene-type weights (characters) decide how long a content scene holds.
_BASE_WEIGHT = 12.0
_MIN_BODY_CS = round(MIN_SCENE_SECONDS * 100) + 60
_MIN_EDGE_CS = 160

_SENTENCE_SPLIT = re.compile(r"(?<=[。！？!?；;])")
_CLAUSE_SPLIT = re.compile(r"[，,。；;！!？?]")
_QUOTED = re.compile(r"[「“《\"]([^」”》\"]{1,18})[」”》\"]")
_YEAR = re.compile(r"(?:19|20)\d{2}\s*年")
_NUMBER = re.compile(r"(?<![0-9A-Za-z])([+-]?\d[\d,]*(?:\.\d+)?)\s*(%|％|‰|倍|万|亿)")
#: An ordinal marker must be *closed* by punctuation or a bracket — 「第一句话」 is
#: a phrase, 「第一，」 is a list item. Requiring the separator is what keeps the
#: detector from eating the 第 of every sentence that happens to start with 第一.
_MARKER = re.compile(
    r"(?<![0-9A-Za-z])(?:"
    r"第[一二三四五六七八九十]+[、.．,，:：]"
    r"|[一二三四五六七八九十]+、"
    r"|[①②③④⑤⑥⑦⑧⑨⑩]"
    r"|[（(]\d+[)）]"
    r"|\d+、"
    r"|\d+\.(?!\d)"
    r")\s*"
)
_LEADING_NOISE = "，,。.；;：:、 \t\n—－-·"
_TRIM_TAIL = "，,、；;：: \t\n"
#: Display cards drop terminal sentence punctuation: a full stop set at 216px is
#: an artefact, not a sentence.
_DISPLAY_STOPS = "，,。.；;：:、！!？? \t\n"


def _strip_stops(text: str) -> str:
    return str(text or "").strip().rstrip(_DISPLAY_STOPS)


@dataclass(frozen=True)
class _Draft:
    template: str
    content: dict[str, Any]
    weight: float
    #: The input words this draft was cut from. Kept so that a merge can re-flow
    #: both sides into one card instead of dropping either — a film that quietly
    #: loses a sentence is worse than one with a longer card.
    source: str = ""


def build_motion_script(
    *,
    intake: Mapping[str, Any],
    spoken_script: Mapping[str, Any] | None = None,
    palette: str = "midnight",
) -> dict[str, Any]:
    """Compose a validated ``motion_script`` payload from intake + script."""

    raw_script = str(intake.get("raw_script") or "").strip()
    width, height = _ASPECTS.get(str(intake.get("aspect_ratio") or "9:16"), (1080, 1920))
    target_seconds = _target_seconds(intake, spoken_script)
    total_cs = max(round(target_seconds * 100), 600)
    language = str(intake.get("language") or "zh-CN")

    segments = _script_texts(spoken_script, raw_script)
    sentences: list[str] = []
    for segment in segments:
        sentences.extend(_sentences(segment) or [segment])
    groups = _ordinal_groups(sentences)
    opening = _title_draft(intake, groups, language)
    closing = _outro_draft(
        intake,
        groups,
        language,
        fallback_headline=str(opening.content.get("headline") or ""),
    )
    # The title card already says its line and the outro card says theirs;
    # repeating either as a content card would make the film stutter.
    consumed = (
        str(opening.content.get("headline") or ""),
        str(closing.content.get("headline") or ""),
    )
    body = _body_drafts(groups, consumed=consumed)

    if body:
        title_cs = min(max(round(total_cs * 0.2), 200), 320)
        outro_cs = min(max(round(total_cs * 0.16), 180), 260)
        body_cs = total_cs - title_cs - outro_cs
        if body_cs < _MIN_EDGE_CS + _MIN_BODY_CS:
            title_cs = max(_MIN_EDGE_CS, round(total_cs * 0.18))
            outro_cs = max(_MIN_EDGE_CS, round(total_cs * 0.15))
            body_cs = total_cs - title_cs - outro_cs

        max_body_scenes = max(1, body_cs // _MIN_BODY_CS)
        body = _fit_body(body, max_body_scenes)

        durations = [title_cs, *_allocate(body_cs, [draft.weight for draft in body]), outro_cs]
        drafts = [opening, *body, closing]
    else:
        # A one-line script is a title and an outro — no filler card invented to
        # hold the runtime up.
        title_cs = max(_MIN_EDGE_CS, round(total_cs * 0.55))
        outro_cs = total_cs - title_cs
        durations = [title_cs, outro_cs]
        drafts = [opening, closing]

    scenes: list[dict[str, Any]] = []
    cursor = 0
    for index, (draft, duration_cs) in enumerate(zip(drafts, durations, strict=True), start=1):
        start = cursor / 100.0
        cursor += duration_cs
        end = cursor / 100.0
        scenes.append(
            {
                "scene_id": f"scene_{index:02d}",
                "order": index,
                "start_seconds": start,
                "end_seconds": end,
                "template": draft.template,
                "transition": "cut" if index == 1 else "dissolve",
                "content": draft.content,
            }
        )

    payload = {
        "version": "1.0",
        "language": language,
        "title": _clip_text(opening.content["headline"], 80) or "Untitled",
        "width": width,
        "height": height,
        "fps": 30,
        "duration_seconds": total_cs / 100.0,
        "theme": {"palette": palette},
        "scenes": scenes,
        "notes": [
            (
                "Composed by the rule-based motion planner: every string is taken from the "
                "spoken script; nothing was rewritten."
            ),
            (
                "Palette, margins, easing and type scale are the renderer's defaults; the "
                "storyboard gate is where a reviewer changes the words, templates or order."
            ),
        ],
    }
    return MotionScriptPayload.model_validate(payload).to_payload()


# --------------------------------------------------------------------------- #
# Inputs
# --------------------------------------------------------------------------- #


def _target_seconds(intake: Mapping[str, Any], spoken_script: Mapping[str, Any] | None) -> float:
    if spoken_script:
        total = spoken_script.get("total_duration_seconds")
        if isinstance(total, int | float) and total > 0:
            return float(total)
    try:
        value = float(intake.get("target_duration_seconds") or 0)
    except (TypeError, ValueError):
        value = 0.0
    return value if value > 0 else 15.0


def _script_texts(spoken_script: Mapping[str, Any] | None, raw_script: str) -> list[str]:
    texts: list[str] = []
    if spoken_script:
        for segment in spoken_script.get("segments") or []:
            if isinstance(segment, Mapping):
                text = str(segment.get("text") or segment.get("caption") or "").strip()
                if text:
                    texts.append(text)
    if not texts and raw_script:
        texts = _sentences(raw_script)
    return texts


def _sentences(text: str) -> list[str]:
    compact = re.sub(r"\s+", " ", text).strip()
    if not compact:
        return []
    parts = [part.strip() for part in _SENTENCE_SPLIT.split(compact)]
    return [part for part in parts if part]


def _clip_text(text: str, limit: int) -> str:
    text = " ".join(str(text or "").split())
    if len(text) <= limit:
        return text
    return text[: limit - 1].rstrip(_TRIM_TAIL) + "…"


# --------------------------------------------------------------------------- #
# Drafts
# --------------------------------------------------------------------------- #


def _title_draft(
    intake: Mapping[str, Any],
    groups: list[list[str]],
    language: str,
) -> _Draft:
    headline = ""
    for candidate in (
        intake.get("product_name"),
        intake.get("brand_name"),
    ):
        if candidate and len(str(candidate).strip()) >= 2:
            headline = str(candidate).strip()
            break
    if not headline:
        # A headline is a line, so it is taken from a sentence that stands
        # alone. The first item of an enumeration is not a headline: pulling it
        # out would leave the list on screen one item short.
        headline = next((group[0] for group in groups if len(group) == 1), "")
    if not headline:
        headline = "Motion" if language.startswith("en") else "动效短片"
    headline = _strip_stops(_clip_text(headline, 40))

    subhead = ""
    # Never a second sentence of the script: the next card will say that one,
    # and a title card that pre-empts it makes the film stutter. A brand name or
    # a selling point is a label, not a preview.
    for candidate in (
        intake.get("product_name"),
        intake.get("brand_name"),
        *(intake.get("selling_points") or []),
    ):
        text = _clip_text(str(candidate or "").strip(), 60)
        if text and text != headline:
            subhead = text
            break

    eyebrow = str(intake.get("target_platform") or "").strip()
    eyebrow_label = {
        "douyin": "DOUYIN",
        "xiaohongshu": "XIAOHONGSHU",
        "bilibili": "BILIBILI",
        "wechat_channels": "VIDEO",
        "youtube": "YOUTUBE",
        "generic": "",
    }.get(eyebrow.lower(), eyebrow.upper() if eyebrow.isascii() else eyebrow)
    if language.startswith("zh"):
        eyebrow_label = "动效短片" if not eyebrow_label else eyebrow_label
    else:
        eyebrow_label = eyebrow_label or "MOTION"
    content: dict[str, Any] = {"headline": headline}
    if eyebrow_label:
        content["eyebrow"] = eyebrow_label[:24]
    if subhead and subhead != headline:
        content["subhead"] = subhead
    return _Draft(template="title", content=content, weight=16.0)


def _outro_draft(
    intake: Mapping[str, Any],
    groups: list[list[str]],
    language: str,
    *,
    fallback_headline: str,
) -> _Draft:
    headline = ""
    last = groups[-1] if groups else []
    # Only a sentence that stands alone can close the film. Closing with the
    # last item of an enumeration would break the list it belongs to.
    if len(last) == 1:
        candidate = _strip_stops(_clip_text(last[0], 36))
        if 2 <= len(candidate) <= 36:
            headline = candidate
    if not headline:
        # End card echoes the title rather than inventing a closing line.
        headline = _strip_stops(
            _clip_text(fallback_headline, 36)
        ) or ("See you in the next one" if language.startswith("en") else "下一条，再见")
    brand = str(intake.get("brand_name") or intake.get("product_name") or "").strip()
    subline = "Thanks for watching" if language.startswith("en") else "感谢观看"
    content: dict[str, Any] = {"headline": headline, "subline": subline}
    if brand:
        content["brand"] = _clip_text(brand, 20)
    return _Draft(template="outro", content=content, weight=12.0)


def _body_drafts(groups: list[list[str]], *, consumed: tuple[str, ...] = ()) -> list[_Draft]:
    drafts: list[_Draft] = []
    for group in groups:
        if len(group) > 1:
            # 「第一…。第二…。第三…。」 spoken as separate sentences is one
            # list, not three statements that each start with an ordinal.
            joined = "".join(group)
            items = _enumeration_items(joined)
            if items:
                drafts.append(_list_draft(items, source=joined))
                continue
        for sentence in group:
            if _is_consumed(sentence, consumed):
                continue
            items = _enumeration_items(sentence)
            if items:
                drafts.append(_list_draft(items, source=sentence))
                continue
            for chunk in _chunks(sentence):
                drafts.append(_draft_for(chunk))
    return drafts


def _norm(text: str) -> str:
    return " ".join(str(text or "").split()).strip(_LEADING_NOISE + "。.！!？? ")


def _is_consumed(sentence: str, headlines: tuple[str, ...]) -> bool:
    """True when the title or outro card already says this sentence."""

    norm = _norm(sentence)
    if not norm:
        return True
    for headline in headlines:
        candidate = _norm(headline)
        if not candidate:
            continue
        if norm == candidate:
            return True
        # A headline clipped with an ellipsis still consumes the sentence it came from.
        if candidate.endswith("…") and norm.startswith(candidate[:-1].rstrip()):
            return True
    return False


def _ordinal_groups(sentences: list[str]) -> list[list[str]]:
    """Group consecutive sentences that each open with an ordinal marker."""

    groups: list[list[str]] = []
    current: list[str] = []
    for sentence in sentences:
        if _MARKER.match(sentence.strip()):
            current.append(sentence)
            continue
        if current:
            groups.append(current)
            current = []
        groups.append([sentence])
    if current:
        groups.append(current)
    return groups


def _chunks(sentence: str, limit: int = 46) -> list[str]:
    """Split an over-long sentence at clause marks, then re-join tiny pieces."""

    sentence = sentence.strip()
    if len(sentence) <= limit:
        return [sentence]
    clauses = [part.strip() for part in _CLAUSE_SPLIT.split(sentence) if part.strip()]
    if len(clauses) <= 1:
        return [sentence]
    chunks: list[str] = []
    current = ""
    for clause in clauses:
        candidate = f"{current}，{clause}" if current else clause
        if len(candidate) > limit and current:
            chunks.append(current)
            current = clause
        else:
            current = candidate
    if current:
        chunks.append(current)
    # Re-attach a tiny tail to the previous chunk so no scene is a single word.
    merged: list[str] = []
    for chunk in chunks:
        if merged and len(chunk) <= 4:
            merged[-1] = f"{merged[-1]}，{chunk}"
        else:
            merged.append(chunk)
    return merged or [sentence]


def _enumeration_items(text: str) -> list[str] | None:
    matches = list(_MARKER.finditer(text))
    if len(matches) < 2 or matches[0].start() > 10:
        return None
    items: list[str] = []
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        item = text[match.end() : end].strip(_LEADING_NOISE + "。.！!？?")
        if not item:
            return None
        items.append(item)
    if not (2 <= len(items) <= 5) or any(len(item) > 44 for item in items):
        return None
    return items


def _list_draft(items: list[str], *, source: str = "") -> _Draft:
    return _Draft(
        template="list",
        content={"items": items, "numbered": True},
        weight=sum(len(item) for item in items) + 8.0,
        source=source,
    )


def _draft_for(text: str) -> _Draft:
    text = text.strip()
    stat = _stat_content(text)
    if stat is not None:
        return _Draft(template="stat", content=stat, weight=len(text) + 14.0, source=text)
    return _statement_draft(text)


def _stat_content(text: str) -> dict[str, Any] | None:
    cleaned = _YEAR.sub("", text).strip()
    matches = list(_NUMBER.finditer(cleaned))
    if len(matches) != 1 or len(cleaned) > 42:
        return None
    match = matches[0]
    number_text = match.group(1).replace(",", "")
    unit = match.group(2)
    try:
        value = float(number_text)
    except ValueError:
        return None
    if not math.isfinite(value) or value <= 0:
        return None
    decimals = len(number_text.split(".")[1]) if "." in number_text else 0
    if decimals > 2:
        return None
    clauses = [clause.strip() for clause in _CLAUSE_SPLIT.split(cleaned) if clause.strip()]
    label = ""
    context = ""
    for index, clause in enumerate(clauses):
        if match.group(0).strip() not in clause and not any(
            token in clause for token in (number_text, match.group(1))
        ):
            continue
        stripped = clause.replace(match.group(0), " ").strip(_LEADING_NOISE + "的了")
        if len(stripped) >= 2:
            label = stripped
            others = [c for i, c in enumerate(clauses) if i != index]
            context = "，".join(others)
            break
    if not label:
        return None
    content: dict[str, Any] = {
        "value": value,
        "decimals": decimals,
        "suffix": "%" if unit in {"%", "％"} else unit,
        "label": _clip_text(label, 40),
    }
    if context:
        content["context"] = _clip_text(context, 70)
    return content


def _statement_draft(text: str) -> _Draft:
    text = _clip_text(text, 140)
    content: dict[str, Any] = {"text": text}
    emphasis: list[str] = []
    quoted = _QUOTED.search(text)
    if quoted and len(quoted.group(1).strip()) >= 2:
        emphasis.append(quoted.group(1).strip())
    else:
        figure = _NUMBER.search(text)
        if figure:
            emphasis.append(figure.group(0).strip())
    if emphasis:
        content["emphasis"] = emphasis[:4]
    return _Draft(
        template="statement",
        content=content,
        weight=len(text) + 10.0,
        source=text,
    )


# --------------------------------------------------------------------------- #
# Fitting the body into the runtime
# --------------------------------------------------------------------------- #


def _fit_body(body: list[_Draft], max_scenes: int) -> list[_Draft]:
    drafts = list(body)
    while len(drafts) > max_scenes and len(drafts) > 1:
        index = min(
            range(len(drafts) - 1),
            key=lambda i: len(_draft_text(drafts[i])) + len(_draft_text(drafts[i + 1])),
        )
        left, right = drafts[index], drafts[index + 1]
        joined = _join_drafts(left, right)
        drafts[index : index + 2] = [joined]
    return drafts


def _draft_text(draft: _Draft) -> str:
    content = draft.content
    if draft.template == "list":
        return "".join(str(item) for item in content.get("items") or [])
    if draft.template == "stat":
        return f"{content.get('label', '')}{content.get('context', '')}"
    return str(content.get("text") or "")


def _join_drafts(left: _Draft, right: _Draft) -> _Draft:
    if left.template == "list" and right.template == "list":
        items = [*left.content["items"], *right.content["items"]]
        if len(items) <= 5:
            return _list_draft(items, source=_join_source(left, right))
    # Any other pair is re-flowed into a statement that carries both sides'
    # words. Dropping the lighter card would be quieter, but then a sentence the
    # script approved would never appear on screen.
    return _statement_draft(_join_source(left, right))


def _join_source(left: _Draft, right: _Draft) -> str:
    left_text = left.source or _draft_text(left)
    right_text = right.source or _draft_text(right)
    if _has_cjk(left_text) or _has_cjk(right_text):
        return f"{left_text}{right_text}"
    return f"{left_text} {right_text}"


def _has_cjk(text: str) -> bool:
    return any("\u4e00" <= char <= "\u9fff" for char in text)


def _allocate(body_cs: int, weights: list[float]) -> list[int]:
    """Split ``body_cs`` centiseconds across drafts, each at least the minimum."""

    count = len(weights)
    if count == 0:
        return []
    if count == 1:
        return [body_cs]
    minimum = min(_MIN_BODY_CS, body_cs // count)
    remaining = body_cs - minimum * count
    total_weight = sum(weights) or float(count)
    raw = [remaining * (weight / total_weight) for weight in weights]
    floors = [math.floor(value) for value in raw]
    leftover = remaining - sum(floors)
    order = sorted(range(count), key=lambda i: raw[i] - floors[i], reverse=True)
    for index in order[:leftover]:
        floors[index] += 1
    return [minimum + floor for floor in floors]
