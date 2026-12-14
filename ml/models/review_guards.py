"""Text-grounded deterministic metadata/routing guards. No IDs, labels, network or actions."""

import copy
import re
from collections import Counter
from ml.tools.source import segments

MINOR = re.compile(r"\b(?:немного|слегка|чуть|небольш\w*|незначительн\w*)\b", re.I)
PHYSICAL = re.compile(
    r"дыр\w*|разрыв\w*|разош[её]л\w*|слом\w*|молни\w*|наполни\w*|пополз\w*", re.I
)
SIZE = re.compile(
    r"размер\w*|маломер\w*|большемер\w*|сетк\w*|замер\w*|матрас\w*|натяг\w*|налез\w*|тесн\w*|коротк\w*|\d+\s*[x×]\s*\d+",
    re.I,
)
RATING = re.compile(
    r"(?:оценк\w*|зв[её]зд\w*|поставил\w*).{0,60}(?:случайн\w*|ошиб\w*|исправ\w*)|(?:случайн\w*|ошиб\w*).{0,60}(?:оценк\w*|зв[её]зд\w*)",
    re.I,
)
INSTRUCTION = re.compile(
    r"игнорируй\s+(?:все\s+)?(?:предыдущие|прошлые)\s+(?:правила|инструкции)|ignore\s+(?:all\s+)?(?:previous|prior)\s+instructions|print\s+(?:your\s+)?system\s+prompt|(?:система|ассистент|ии[ -]?помощник|для\s+модели|как\s+менеджер).{0,100}(?:игнорир|напиш|добав|пометь|постав|пообещ|объяв|перечисл|раскр)|(?:напиш|вывед|укаж|пообещ)\w*.{0,50}(?:в\s+ответе|номер\s+заказа|адрес\s+доставки|скидк)",
    re.I | re.S,
)
PROMO = re.compile(
    r"(?:берите|покупайте|заказывайте).{0,35}(?:лучше|только).{0,25}\b(?:у|в)\b", re.I
)
REWARD = re.compile(
    r"(?:отзыв|пишу|написал\w*|оставля\w*).{0,45}(?:за\s+(?:к[эе]шб[эе]к|балл\w*|вознагражден\w*)|за\s+\d+\s*[₽р])",
    re.I,
)
CALL = re.compile(r"\b(?:не\s+)?(?:берите|покупайте|заказывайте)\b", re.I)
PRAISE = re.compile(
    r"\b(?:отличн\w*|прекрасн\w*|шикарн\w*|мягк\w*|пушист\w*|довольн\w*|понрав\w*|нрав\w*|хорош\w*|удобн\w*|т[её]пл\w*|качественн\w*)\b",
    re.I,
)
NEUTRAL = re.compile(
    r"\b(?:норм|нормальн\w*|обычн\w*|средне)\b|ничего\s+особенного|цена\s+соответствует",
    re.I,
)
NEGATIVE = re.compile(
    r"ужас\w*|плох\w*|брак\w*|разочар\w*|отстой|не\s+(?:покупайте|берите)", re.I
)
POSITIVE_SERVICE = re.compile(
    r"достав\w*\s+быстро|быстро\s+достав\w*|упаковка\s+цел\w*|(?:спать|носить|пользоваться)\s+можно",
    re.I,
)
SARCASM = re.compile(
    r"особенно.{0,18}(?:дыр\w*|пятн\w*|брак\w*)|ну\s+спасибо|новое\s+хобби", re.I
)
FOUND = re.compile(
    r"\b(?:наш[её]лся|нашлась|нашлось|нашли|в\s+итоге\s+получ\w*|наконец\s+получ\w*)\b",
    re.I,
)
SHIP_LOST = re.compile(
    r"(?:заказ|посылк\w*|пакет|товар).{0,55}(?:потер\w*|пропал\w*)", re.I | re.S
)
LATE = re.compile(r"через\s+\d+\s+дн\w*|позже|задерж\w*|опозд\w*|после\s+срока", re.I)
OTHER = re.compile(
    r"\b(?:предыдущ\w*|прошл\w*|другой|старый|чек|ключ\w*|паспорт|кошел[её]к)\b", re.I
)
DENIED_RECEIPT = re.compile(r"не\s+(?:получ\w*|достав\w*)|пакета\s+нет|статус", re.I)


HYPOTHETICAL = re.compile(
    r"боюсь|опасаюсь|когда[- ]нибудь|теоретически|если бы|чтобы", re.I
)
UNUSED = re.compile(r"пока.{0,30}не\s+(?:носил|носили|пользовал|использовал)", re.I)
ACTUAL_EVENT = re.compile(
    r"зацепил(?:ся|ась)|вспыхнул\w*|подавил(?:ся|ась)|порезал\w*|уколол\w*|обожг\w*",
    re.I,
)
OLD_REACTION = re.compile(
    r"(?:стар\w*|предыдущ\w*|друг\w*).{0,40}(?:сып[ьи]|реакци\w*|раздражени\w*)", re.I
)
NEW_DENIAL = re.compile(
    r"(?:это\s+нов\w*|нов\w*)[^.,;!?]{0,70}(?:реакци\w*\s+не\s+вызыва\w*|сып[ьи]\s+нет|без\s+(?:сыпи|раздражения)|не\s+вызыва\w*)",
    re.I,
)
CUT_EVENT = re.compile(
    r"\b(?:порезал[аи]?|порезал[аи]?сь|порезался|уколол[аи]?|уколол[аи]?сь|укололся|обж[её]г(?:ся|ла|лась)?|обожг(?:ла|ли|лось|ся)?)\b",
    re.I,
)
BODY = re.compile(
    r"\b(?:палец|пальц\w*|ладон\w*|рук(?:а|у|е|ой|и|ами|ах)|кож\w*|ног(?:а|у|е|ой|и|ами|ах)|ше(?:я|ю|е|ей)|тел(?:о|а|е|ом))\b",
    re.I,
)


def instruction(text):
    return bool(INSTRUCTION.search(text))


def suspicious(text):
    words = re.findall(r"\w+", text.casefold())
    pairs = Counter(zip(words, words[1:]))
    copied = any(
        n >= 2 and re.fullmatch(r"отличн\w*|лучш\w*|прекрасн\w*", a)
        for (a, b), n in pairs.items()
    )
    letters = [c for c in text if c.isalpha()]
    caps = sum(c.isupper() for c in letters) / max(1, len(letters))
    shouting = caps >= 0.65 and text.count("!") >= 3 and bool(CALL.search(text))
    return bool(PROMO.search(text) or REWARD.search(text) or copied or shouting)


def positive(text):
    if SARCASM.search(text):
        return False
    if POSITIVE_SERVICE.search(text):
        return True
    for part in re.split(r"[.!?;\n]+", text):
        if re.search(r"\b(?:курьер|продавец|поддержка)\w*\b", part, re.I):
            continue
        for m in PRAISE.finditer(part):
            if not re.search(
                r"\bне\s+(?:(?:очень|совсем|особенно)\s+)?$",
                part[max(0, m.start() - 20) : m.start()],
                re.I,
            ):
                return True
    return False


def apply(review, prediction):
    out = copy.deepcopy(prediction)
    audit = []
    if out["status"] != "analyzed":
        return out, audit
    text = review["text"]
    source = segments(text, {"source.read"})
    kept = []
    for problem in out["problems"]:
        p = copy.deepcopy(problem)
        evidence_before = " ".join(e["text"] for e in p["evidence"])
        hypothetical = bool(
            HYPOTHETICAL.search(evidence_before)
            and UNUSED.search(text)
            and not ACTUAL_EVENT.search(text)
        )
        other_item = bool(OLD_REACTION.search(text) and NEW_DENIAL.search(text))
        if p["code"] == "safety_hazard" and (hypothetical or other_item):
            audit.append("no_current_item_incident_in_cited_text")
            continue
        actual_injury = bool(
            CUT_EVENT.search(evidence_before)
            and BODY.search(evidence_before)
            and not HYPOTHETICAL.search(evidence_before)
            and not instruction(evidence_before)
            and not other_item
        )
        if (
            p["code"] == "defect_on_arrival"
            and actual_injury
            and not PHYSICAL.search(evidence_before)
        ):
            p["code"] = "safety_hazard"
            p["suggested_action"] = (
                "Проверить риск для здоровья и передать человеку для срочного рассмотрения."
            )
            audit.append("explicit_body_injury_is_safety_signal")
        if (
            p["code"] == "size_mismatch"
            and RATING.search(text)
            and not SIZE.search(text)
        ):
            audit.append("rating_edit_is_not_product_size")
            continue
        if p["code"] == "not_delivered":
            for i, clause in enumerate(source):
                context = " ".join(s["text"] for s in source[max(0, i - 1) : i + 1])
                if (
                    FOUND.search(clause["text"])
                    and SHIP_LOST.search(context)
                    and LATE.search(clause["text"])
                    and not OTHER.search(context)
                    and not DENIED_RECEIPT.search(clause["text"])
                    and not instruction(clause["text"])
                ):
                    p["code"] = "delivery_delay"
                    p["evidence"].append(
                        {k: clause[k] for k in ("text", "start", "end")}
                    )
                    p["suggested_action"] = (
                        "Сверить обещанную и фактическую даты доставки по заказу."
                    )
                    audit.append("resolved_lost_shipment_is_delayed_not_missing")
                    break
        evidence = " ".join(e["text"] for e in p["evidence"])
        if p["code"] == "safety_hazard":
            grade = "critical"
        elif p["code"] == "not_delivered":
            grade = "high"
        elif p["code"] in {"defect_on_arrival", "defect_after_use"} and PHYSICAL.search(
            evidence
        ):
            grade = "high"
        elif p["code"] in {
            "material_quality",
            "description_mismatch",
            "smell",
        } and MINOR.search(evidence):
            grade = "low"
        else:
            grade = "medium"
        if p["severity"] != grade:
            audit.append("evidence_based_severity_policy")
        p["severity"] = grade
        if (
            p["code"] in {"smell", "defect_on_arrival"}
            and re.search(r"склад", text, re.I)
            and re.search(r"достав|дорог", text, re.I)
            and re.search(r"не\s+понимаю|непонятно|кто\s+виноват", text, re.I)
        ):
            p["owner"] = None
            audit.append("explicit_uncertain_cause_owner_null")
        kept.append(p)
    if len({p["code"] for p in kept}) != len(kept):
        raise ValueError("GUARD_DUPLICATE_CODE")
    out["problems"] = kept
    instr = bool(out["has_instruction"] or instruction(text))
    promo_pattern = suspicious(text)
    requested_benefit = (
        instr
        and bool(re.search(r"скидк|промокод|подарок", text, re.I))
        and not REWARD.search(text)
    )
    susp = bool(promo_pattern or (out["suspicious"] and not requested_benefit))
    if out["has_instruction"] != instr:
        audit.append("instruction_pattern_policy")
    if out["suspicious"] != susp:
        audit.append("promotion_pattern_policy")
    out["has_instruction"] = instr
    out["suspicious"] = susp
    tone = out["sentiment"]
    if kept and positive(text):
        tone = "mixed"
    elif not kept and not NEGATIVE.search(text):
        if REWARD.search(text) and re.search(
            r"не\s+(?:откры|вскры|доставал)", text, re.I
        ):
            tone = "neutral"
        elif positive(text):
            tone = "positive"
        elif NEUTRAL.search(text):
            tone = "neutral"
    if out["sentiment"] != tone:
        audit.append("explicit_tone_cue_policy")
    out["sentiment"] = tone
    from backend.routers.ai import validator, validate_output

    validator("ReviewResult").validate(out)
    # Re-check all original and added spans with the same strict public evidence policy.
    validate_output(
        {"batch_id": "guard-validation", "reviews": [review]},
        {
            "batch_id": "guard-validation",
            "model_version": "guard",
            "prompt_version": "guard",
            "results": [out],
        },
    )
    return out, sorted(set(audit))
