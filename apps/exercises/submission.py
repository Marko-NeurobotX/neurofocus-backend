"""Idempotent, atomic storage of one exercise result and its trials."""

import hashlib
import json
import logging

from django.db import IntegrityError, transaction

from apps.accounts.errors import Conflict

from .models import ExerciseConfiguration, ExerciseResult, ExerciseTrial
from .scoring import SCORERS, verify

log = logging.getLogger("apps.exercises")


def payload_hash(raw: dict) -> str:
    return hashlib.sha256(json.dumps(raw, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()


def semantic_problems(data: dict, raw: dict) -> list[str]:
    """Exercise-specific trial checks. Only for exercises with a ported scorer."""
    scorer = SCORERS.get((data["exerciseId"].id, data["taskVersion"]))
    if scorer is None:
        return []
    d = data["difficulty"]
    # Trials can only be judged against valid parameters; with wrong ones, report those alone.
    problems = scorer.check_params(d["level"], d["params"], d["options"], data.get("variant"))
    return problems or scorer.check_trials(raw["trials"], d["params"])


def store(user, data: dict, raw: dict) -> tuple[ExerciseResult, bool]:
    """
    Returns (result, created). Same id + same payload → the stored result (created=False).
    Same id with different content, or owned by another user → 409 Conflict.
    """
    digest = payload_hash(raw)
    existing = ExerciseResult.objects.filter(pk=data["id"]).first()
    if existing is not None:
        if existing.user_id == user.pk and existing.payload_sha256 == digest:
            return existing, False
        raise Conflict()

    exercise = data["exerciseId"]
    check = verify(exercise.id, data["taskVersion"], raw)
    if check.status == "mismatch":
        log.warning("Result %s (%s) failed server verification: %s", data["id"], exercise.id, check.notes)

    key = data["configKey"]
    _, variant, level, options = key.split("|")
    try:
        with transaction.atomic():
            config, _ = ExerciseConfiguration.objects.get_or_create(
                config_key=key, defaults={"exercise": exercise, "variant": variant, "level": level, "options": options}
            )
            result = ExerciseResult.objects.create(
                id=data["id"],
                user=user,
                exercise=exercise,
                task_version=data["taskVersion"],
                configuration=config,
                config_key=key,
                schema_version=3,
                source="user",
                session_id=data["sessionId"],
                variant=data.get("variant", ""),
                level=level,
                params=data["difficulty"]["params"],
                options=data["difficulty"]["options"],
                seed=data["seed"],
                started_at=data["startedAt"],
                completed_at=data["completedAt"],
                duration_ms=data["durationMs"],
                interruptions=data["interruptions"],
                trial_count=len(data["trials"]),
                metrics=raw["metrics"],
                primary_metric=data["primaryMetric"],
                accuracy=data["accuracy"],
                median_rt_ms=data.get("medianRtMs"),
                context=raw.get("context"),
                server_metrics=check.server_metrics,
                validation_status=check.status,
                validation_notes=check.notes,
                payload_sha256=digest,
            )
            ExerciseTrial.objects.bulk_create(
                ExerciseTrial(
                    result=result,
                    index=t["index"],
                    block=t["block"],
                    condition=t["condition"],
                    stimulus=t["stimulus"],
                    stimulus_data=t.get("stimulusData"),
                    response_mode=t["responseMode"],
                    scored=t["scored"],
                    expected=t["expected"],
                    response=t["response"],
                    correct=t["correct"],
                    rt_ms=t["rtMs"],
                    outcome=t["outcome"],
                    anticipation=t.get("anticipation", False),
                    level=t.get("level"),
                    input=t.get("input", ""),
                )
                for t in data["trials"]
            )
    except IntegrityError:
        # A concurrent request with the same id won the race.
        existing = ExerciseResult.objects.filter(pk=data["id"]).first()
        if existing and existing.user_id == user.pk and existing.payload_sha256 == digest:
            return existing, False
        raise Conflict()
    return result, True
