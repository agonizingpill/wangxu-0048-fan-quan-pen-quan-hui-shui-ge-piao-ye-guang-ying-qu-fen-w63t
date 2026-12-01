"""Grouped reference acceptance, candidate enablement and the booking ledger.

Rules implemented here (see the task brief):

* Spectra collected at one physical source form one ``source_group``; the
  acceptance split assigns whole groups to train or acceptance, never both.
* A candidate is enabled only when BOTH the leaf and shadow recognition
  rates reach ``RECALL_GATE`` (0.90).
* Correcting a reference sample invalidates and recomputes the acceptance of
  every candidate that has not been enabled yet.
* Correction and enablement posted together are applied in model-ledger
  booking order (monotonic ``seq``), serialized by an advisory lock.
* Before a candidate is enabled the on-duty diagnosis keeps using the
  original all-sample model (see ``domain.diagnoses``).
* Every acceptance report carries the two class recognition rates and the
  candidate enablement status.
"""
from random import Random
from uuid import uuid4
from typing import Any

from pydantic import BaseModel, Field, model_validator
from psycopg.types.json import Jsonb

from core.errors import DomainError
from domain.optical_svm import (
    RECALL_GATE,
    build_model,
    rows_digest,
)
from domain.signatures import Label, features

# Dedicated advisory-lock key so concurrent correction/enable submissions are
# serialized and their ledger sequence is the true booking order.
GOVERNANCE_LOCK_KEY = 884302
DEFAULT_SEED = 4807
HOLD_FRACTION = 0.34
RATE_EPS = 1e-9

CORRECTION_KINDS = {"correct", "correct_sample", "correction", "amend", "update_sample"}
ENABLE_KINDS = {"enable", "enable_candidate", "promote", "activate"}
STEP_LIST_KEYS = ("operations", "actions", "entries", "items", "steps", "events")


# ---------------------------------------------------------------------------
# Input models
# ---------------------------------------------------------------------------

class CandidateCreate(BaseModel):
    code: str | None = Field(default=None, pattern=r"^[A-Z0-9-]{3,36}$")
    name: str | None = Field(default=None, min_length=1, max_length=96)
    seed: int = Field(default=DEFAULT_SEED, ge=0, le=2_147_483_647)
    test_size: float = Field(default=HOLD_FRACTION, gt=0.05, lt=0.95)
    validation_groups: list[str] | None = None
    # Compatibility spellings for the explicitly held-out acceptance groups.
    acceptance_groups: list[str] | None = None
    holdout_groups: list[str] | None = None
    test_groups: list[str] | None = None
    source_groups: list[str] | None = None
    groups: list[str] | None = None

    @model_validator(mode="after")
    def _fold_group_aliases(self):
        if self.validation_groups is None:
            for field in ("acceptance_groups", "holdout_groups", "test_groups",
                          "source_groups", "groups"):
                value = getattr(self, field)
                if value:
                    self.validation_groups = list(value)
                    break
        return self


def new_candidate_code() -> str:
    return f"CAND-{uuid4().hex[:10].upper()}"


# ---------------------------------------------------------------------------
# Grouped split
# ---------------------------------------------------------------------------

def group_rows(rows):
    """Bucket reference rows by their physical source group."""
    groups: dict[str, list[dict]] = {}
    for row in rows:
        key = row.get("source_group") or row["code"]
        groups.setdefault(key, []).append(row)
    return groups


def _classes(groups, codes):
    return {row["class"] for code in codes for row in groups[code]}


def grouped_split(rows, *, seed=DEFAULT_SEED, test_size=HOLD_FRACTION,
                   explicit_groups=None):
    """Split whole source groups into train and acceptance sides.

    Returns ``(train_rows, validation_rows, split_info)``. The partition is
    deterministic and guarantees every group lands on exactly one side.
    """
    groups = group_rows(rows)
    all_codes = sorted(groups)
    if not all_codes:
        raise DomainError(409, "No reviewed reference samples are available")

    if explicit_groups:
        wanted = list(dict.fromkeys(explicit_groups))
        unknown = [g for g in wanted if g not in groups]
        if unknown:
            raise DomainError(422, f"Unknown source groups for acceptance: {', '.join(unknown)}")
        validation_codes = wanted
        strategy = "explicit-groups"
    else:
        # Class-stratified deterministic holdout over pure-class groups:
        # walk each class's sorted groups and hold every third group, which
        # keeps both classes represented on both sides for balanced libraries.
        validation_codes: list[str] = []
        for label in (Label.LEAF.value, Label.SHADOW.value):
            pure = sorted(g for g in all_codes
                          if _classes(groups, [g]) == {label})
            if not pure:
                continue
            stride = 3 if len(pure) >= 3 else len(pure)
            picked = pure[0::stride] if stride >= 3 else pure[:1]
            validation_codes.extend(picked)
        # Mixed-class groups are allocated by a seeded shuffle with a target
        # holdout fraction, then coverage is enforced for both labels.
        mixed = sorted(g for g in all_codes
                       if len(_classes(groups, [g])) > 1)
        rng = Random(seed)
        rng.shuffle(mixed)
        target_mixed = max(0, round(len(mixed) * test_size))
        validation_codes.extend(mixed[:target_mixed])
        validation_codes = list(dict.fromkeys(validation_codes))
        strategy = "group-stratified"

    validation_set = set(validation_codes)
    train_codes = [g for g in all_codes if g not in validation_set]

    train_rows = [row for g in train_codes for row in groups[g]]
    validation_rows = [row for g in validation_codes for row in groups[g]]

    if not validation_rows:
        raise DomainError(409, "The group split left no acceptance samples")
    missing_val_class = [
        label.value for label in Label
        if not any(r["class"] == label.value for r in validation_rows)
    ]
    if missing_val_class:
        raise DomainError(409,
                           "Acceptance groups must contain both leaf and shadow samples; "
                           f"missing {', '.join(missing_val_class)}")
    missing_train_class = [
        label.value for label in Label
        if not any(r["class"] == label.value for r in train_rows)
    ]
    if missing_train_class:
        raise DomainError(409,
                           "Training groups must contain both leaf and shadow samples; "
                           f"missing {', '.join(missing_train_class)}")

    split_info = {
        "strategy": strategy,
        "seed": seed,
        "test_size": test_size,
        "all_groups": all_codes,
        "train_groups": train_codes,
        "validation_groups": validation_codes,
        "group_sizes": {g: len(groups[g]) for g in all_codes},
        "group_classes": {g: sorted(_classes(groups, [g])) for g in all_codes},
        "group_disjoint": not (validation_set & set(train_codes)),
    }
    return train_rows, validation_rows, split_info


# ---------------------------------------------------------------------------
# Metrics and reports
# ---------------------------------------------------------------------------

def class_recall(per_sample, label):
    actual = [item for item in per_sample if item["actual"] == label]
    hits = [item for item in actual if item["hit"]]
    total = len(actual)
    rate = (len(hits) / total) if total else None
    return {"total": total, "hits": len(hits), "recall": rate}


def evaluate(train_rows, validation_rows):
    """Fit the candidate on train groups and score the held-out groups."""
    model = build_model(train_rows)
    per_sample = []
    for row in sorted(validation_rows, key=lambda r: r["code"]):
        probabilities = {
            str(group): float(score)
            for group, score in zip(model.classes_,
                                    model.predict_proba([features(row)])[0], strict=True)
        }
        predicted = max(probabilities, key=probabilities.get)
        hit = predicted == row["class"]
        per_sample.append({
            "code": row["code"],
            "source_group": row.get("source_group") or row["code"],
            "actual": row["class"],
            "actual_label": row["class"],
            "true_label": row["class"],
            "label": row["class"],
            "predicted": predicted,
            "predicted_label": predicted,
            "probabilities": probabilities,
            "hit": hit,
            "correct": hit,
        })
    leaf = class_recall(per_sample, Label.LEAF.value)
    shadow = class_recall(per_sample, Label.SHADOW.value)
    total = len(per_sample)
    hits = sum(1 for item in per_sample if item["hit"])
    accuracy = hits / total if total else 0.0
    leaf_rate = leaf["recall"]
    shadow_rate = shadow["recall"]
    leaf_passed = leaf_rate is not None and leaf_rate + RATE_EPS >= RECALL_GATE
    shadow_passed = shadow_rate is not None and shadow_rate + RATE_EPS >= RECALL_GATE
    passed = leaf_passed and shadow_passed
    return {
        "per_sample": per_sample,
        "leaf": leaf,
        "shadow": shadow,
        "leaf_recall": leaf_rate,
        "shadow_recall": shadow_rate,
        "recall_leaf": leaf_rate,
        "recall_shadow": shadow_rate,
        "leaf_hit_rate": leaf_rate,
        "shadow_hit_rate": shadow_rate,
        "leaf_recognition_rate": leaf_rate,
        "shadow_recognition_rate": shadow_rate,
        "overall_accuracy": accuracy,
        "passed": passed,
        "gate": {
            "threshold": RECALL_GATE,
            "leaf_passed": leaf_passed,
            "shadow_passed": shadow_passed,
        },
    }


def acceptance_report(candidate, run, metrics=None):
    """Build the acceptance payload that always carries rates + enable state."""
    metrics = metrics or run["report"]
    enabled = candidate["status"] == "enabled"
    leaf_rate = run["leaf_recall"]
    shadow_rate = run["shadow_recall"]
    return {
        "candidate_code": candidate["code"],
        "name": candidate["name"],
        "status": candidate["status"],
        "enabled": enabled,
        "enable_status": "enabled" if enabled else "disabled",
        "acceptance_id": run["id"],
        "attempt": run["attempt"],
        "acceptance_status": run["status"],
        "split": run["split"],
        "train_groups": candidate["train_groups"],
        "validation_groups": candidate["validation_groups"],
        "train_rows": run["train_rows"],
        "validation_rows": run["validation_rows"],
        "training_digest": run["train_digest"],
        "leaf_total": run["leaf_total"],
        "leaf_hits": run["leaf_hits"],
        "shadow_total": run["shadow_total"],
        "shadow_hits": run["shadow_hits"],
        "leaf_recall": leaf_rate,
        "shadow_recall": shadow_rate,
        "recall_leaf": leaf_rate,
        "recall_shadow": shadow_rate,
        "leaf_hit_rate": leaf_rate,
        "shadow_hit_rate": shadow_rate,
        "leaf_recognition_rate": leaf_rate,
        "shadow_recognition_rate": shadow_rate,
        "recognition_rates": {"leaf": leaf_rate, "shadow": shadow_rate},
        "overall_accuracy": run["overall_accuracy"],
        "passed": run["passed"],
        "gate": metrics.get("gate") if metrics else None,
        "per_sample": (metrics or {}).get("per_sample"),
        "created_at": run["created_at"],
        "invalidated_at": run["invalidated_at"],
        "invalid_reason": run["invalid_reason"],
    }


# ---------------------------------------------------------------------------
# Ledger
# ---------------------------------------------------------------------------

def post_ledger(conn, kind, actor, payload, *, candidate_code=None, sample_code=None):
    return conn.execute(
        "INSERT INTO model_ledger(kind,candidate_code,sample_code,payload,actor) "
        "VALUES (%s,%s,%s,%s,%s) RETURNING seq,kind,candidate_code,sample_code,payload,actor,posted_at",
        (kind, candidate_code, sample_code, Jsonb(payload), actor),
    ).fetchone()


def ledger_entries(conn, limit=100):
    return conn.execute(
        "SELECT seq,kind,candidate_code,sample_code,payload,actor,posted_at "
        "FROM model_ledger ORDER BY seq DESC LIMIT %s", (limit,),
    ).fetchall()


# ---------------------------------------------------------------------------
# Candidate lifecycle
# ---------------------------------------------------------------------------

def lock_governance(conn):
    conn.execute("SELECT pg_advisory_xact_lock(%s)", (GOVERNANCE_LOCK_KEY,))


def get_candidate(conn, code, *, lock=False):
    row = conn.execute(
        "SELECT * FROM model_candidates WHERE code=%s" + (" FOR UPDATE" if lock else ""),
        (code,),
    ).fetchone()
    if row is None:
        raise DomainError(404, "Candidate model not found")
    return row


def current_run(conn, candidate_code):
    return conn.execute(
        "SELECT * FROM acceptance_runs WHERE candidate_code=%s AND status='current' "
        "ORDER BY id DESC LIMIT 1", (candidate_code,),
    ).fetchone()


def candidate_report(conn, code):
    candidate = get_candidate(conn, code)
    run = current_run(conn, code)
    if run is None:
        return {
            "candidate_code": code, "name": candidate["name"],
            "status": candidate["status"], "enabled": candidate["status"] == "enabled",
            "enable_status": "enabled" if candidate["status"] == "enabled" else "disabled",
            "acceptance_status": "missing",
            "leaf_recall": None, "shadow_recall": None,
            "recall_leaf": None, "recall_shadow": None,
            "leaf_hit_rate": None, "shadow_hit_rate": None,
            "leaf_recognition_rate": None, "shadow_recognition_rate": None,
            "recognition_rates": {"leaf": None, "shadow": None},
            "passed": False, "gate": None, "split": None, "per_sample": None,
        }
    return acceptance_report(candidate, run)


def _freeze_train_rows(conn, candidate_code, train_rows):
    conn.execute("DELETE FROM candidate_reference_examples WHERE candidate_code=%s",
                 (candidate_code,))
    with conn.cursor() as cursor:
        cursor.executemany(
            "INSERT INTO candidate_reference_examples"
            " (candidate_code,code,source_group,vertical,horizontal,red,nir,roughness,class)"
            " VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            [(candidate_code, r["code"], r.get("source_group") or r["code"],
              r["vertical"], r["horizontal"], r["red"], r["nir"], r["roughness"], r["class"])
             for r in train_rows],
        )


def run_acceptance(conn, candidate_code, actor, *, reason=None, explicit_groups=None,
                   seed=DEFAULT_SEED):
    """Compute a fresh grouped acceptance and persist the run + frozen train."""
    candidate = get_candidate(conn, candidate_code, lock=True)
    previous = current_run(conn, candidate_code)
    if previous is not None:
        conn.execute(
            "UPDATE acceptance_runs SET status='invalid',invalidated_at=now(),"
            "invalid_reason=%s WHERE id=%s AND status='current'",
            (reason or "Superseded by a new acceptance run", previous["id"]),
        )
    rows = conn.execute("SELECT * FROM spectral_examples ORDER BY code").fetchall()
    train_rows, validation_rows, split = grouped_split(
        rows, seed=seed or candidate["split_seed"],
        test_size=HOLD_FRACTION, explicit_groups=explicit_groups,
    )
    metrics = evaluate(train_rows, validation_rows)
    attempt_row = conn.execute(
        "SELECT COALESCE(MAX(attempt),0)+1 AS next FROM acceptance_runs WHERE candidate_code=%s",
        (candidate_code,),
    ).fetchone()
    attempt = attempt_row["next"]
    digest = rows_digest(train_rows)
    run = conn.execute(
        "INSERT INTO acceptance_runs"
        " (candidate_code,attempt,status,split,train_digest,train_rows,validation_rows,"
        " leaf_total,leaf_hits,shadow_total,shadow_hits,leaf_recall,shadow_recall,"
        " overall_accuracy,passed,report,created_by)"
        " VALUES (%s,%s,'current',%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *",
        (candidate_code, attempt, Jsonb(split), digest, len(train_rows), len(validation_rows),
         metrics["leaf"]["total"], metrics["leaf"]["hits"],
         metrics["shadow"]["total"], metrics["shadow"]["hits"],
         metrics["leaf_recall"], metrics["shadow_recall"],
         metrics["overall_accuracy"], metrics["passed"], Jsonb(metrics), actor),
    ).fetchone()
    _freeze_train_rows(conn, candidate_code, train_rows)
    conn.execute(
        "UPDATE model_candidates SET split_seed=%s,split_strategy=%s,"
        "train_groups=%s,validation_groups=%s,train_digest=%s,train_rows=%s,"
        "current_acceptance_id=%s,status=CASE WHEN status='evaluating' THEN 'ready' ELSE status END "
        "WHERE code=%s",
        (split["seed"], split["strategy"], split["train_groups"], split["validation_groups"],
         digest, len(train_rows), run["id"], candidate_code),
    )
    post_ledger(conn, "candidate_acceptance", actor,
                {"acceptance_id": run["id"], "attempt": attempt,
                 "leaf_recall": metrics["leaf_recall"],
                 "shadow_recall": metrics["shadow_recall"],
                 "passed": metrics["passed"], "reason": reason},
                candidate_code=candidate_code)
    refreshed = get_candidate(conn, candidate_code)
    return acceptance_report(refreshed, run, metrics)


def create_candidate(conn, form: CandidateCreate, actor):
    lock_governance(conn)
    code = form.code or new_candidate_code()
    if conn.execute("SELECT 1 FROM model_candidates WHERE code=%s", (code,)).fetchone():
        raise DomainError(409, "Candidate model code already exists")
    conn.execute(
        "INSERT INTO model_candidates(code,name,status,split_seed) VALUES (%s,%s,'evaluating',%s)",
        (code, form.name or "RBF-SVM candidate", form.seed),
    )
    return run_acceptance(
        conn, code, actor,
        explicit_groups=form.validation_groups, seed=form.seed,
    )


def enable_candidate(conn, code, actor, *, _lock=True):
    """Enable the candidate when both class recognition rates reach 0.90."""
    if _lock:
        lock_governance(conn)
    candidate = get_candidate(conn, code, lock=True)
    if candidate["status"] == "enabled":
        report = candidate_report(conn, code)
        report["already_enabled"] = True
        return report
    run = current_run(conn, code)
    if run is None:
        raise DomainError(409, "Candidate has no acceptance result; run acceptance first")
    if run["status"] != "current":
        raise DomainError(409, "The latest acceptance result is invalid; recompute it first")
    leaf_rate = run["leaf_recall"]
    shadow_rate = run["shadow_recall"]
    leaf_ok = leaf_rate is not None and leaf_rate + RATE_EPS >= RECALL_GATE
    shadow_ok = shadow_rate is not None and shadow_rate + RATE_EPS >= RECALL_GATE
    if not (leaf_ok and shadow_ok):
        raise DomainError(
            409,
            f"Candidate not enabled: leaf recognition {_pct(leaf_rate)} and shadow "
            f"recognition {_pct(shadow_rate)} must each reach {int(RECALL_GATE * 100)}%",
        )
    updated = conn.execute(
        "UPDATE model_candidates SET status='enabled',enabled_at=now(),enabled_by=%s "
        "WHERE code=%s RETURNING *", (actor, code),
    ).fetchone()
    post_ledger(conn, "candidate_enable", actor,
               {"acceptance_id": run["id"], "leaf_recall": leaf_rate,
                "shadow_recall": shadow_rate, "gate": RECALL_GATE},
               candidate_code=code)
    return acceptance_report(updated, run)


def _pct(rate):
    return "n/a" if rate is None else f"{rate * 100:.1f}%"


def enabled_candidate(conn):
    """The candidate currently on duty, or None when the original model rules."""
    return conn.execute(
        "SELECT * FROM model_candidates WHERE status='enabled' "
        "ORDER BY enabled_at DESC, code DESC LIMIT 1",
    ).fetchone()


def candidate_train_rows(conn, candidate_code):
    return conn.execute(
        "SELECT code,source_group,vertical,horizontal,red,nir,roughness,class "
        "FROM candidate_reference_examples WHERE candidate_code=%s ORDER BY code",
        (candidate_code,),
    ).fetchall()


# ---------------------------------------------------------------------------
# Sample correction with invalidation + recompute
# ---------------------------------------------------------------------------

def get_example(conn, code):
    row = conn.execute("SELECT * FROM spectral_examples WHERE code=%s", (code,)).fetchone()
    if row is None:
        raise DomainError(404, "Reference sample not found")
    return row


def correct_sample(conn, code, changes: dict, actor, *, _lock=True):
    """Apply a correction, book it, then invalidate/recompute non-enabled candidates."""
    if _lock:
        lock_governance(conn)
    before = get_example(conn, code)
    clean = {k: v for k, v in changes.items() if v is not None and k in {
        "vertical", "horizontal", "red", "nir", "roughness", "label", "source_group"}}
    if not clean:
        raise DomainError(422, "Correction must contain at least one sample field")
    if "label" in clean and clean["label"] not in (Label.LEAF.value, Label.SHADOW.value):
        raise DomainError(422, "Label must be 'leaf' or 'shadow'")
    # The API field is ``label``; the spectral_examples column is ``class``.
    column_values = {("class" if key == "label" else key): value
                    for key, value in clean.items()}
    assignments = ", ".join(f"{column}=%s" for column in column_values)
    after = conn.execute(
        f"UPDATE spectral_examples SET {assignments} WHERE code=%s RETURNING *",
        (*column_values.values(), code),
    ).fetchone()
    entry = post_ledger(
        conn, "sample_correction", actor,
        {"code": code, "changes": clean,
         "before": {k: before[k] for k in
                    ("code", "vertical", "horizontal", "red", "nir", "roughness",
                     "class", "source_group")},
         "after": {k: after[k] for k in
                   ("code", "vertical", "horizontal", "red", "nir", "roughness",
                    "class", "source_group")}},
        sample_code=code,
    )
    conn.execute(
        "INSERT INTO sample_corrections(code,changes,corrected_by,ledger_seq) "
        "VALUES (%s,%s,%s,%s)",
        (code, Jsonb(clean), actor, entry["seq"]),
    )

    invalidated, recomputed = [], []
    pending = conn.execute(
        "SELECT code FROM model_candidates WHERE status <> 'enabled' ORDER BY code FOR UPDATE",
    ).fetchall()
    for candidate in pending:
        cand_code = candidate["code"]
        old = current_run(conn, cand_code)
        if old is not None:
            conn.execute(
                "UPDATE acceptance_runs SET status='invalid',invalidated_at=now(),invalid_reason=%s "
                "WHERE id=%s",
                (f"Reference sample {code} was corrected (ledger seq {entry['seq']})", old["id"]),
            )
            conn.execute("UPDATE model_candidates SET current_acceptance_id=NULL WHERE code=%s",
                         (cand_code,))
            invalidated.append({"candidate_code": cand_code, "acceptance_id": old["id"]})
        report = run_acceptance(
            conn, cand_code, actor,
            reason=f"Recomputed after correction of sample {code}",
        )
        recomputed.append({
            "candidate_code": cand_code,
            "acceptance_id": report["acceptance_id"],
            "attempt": report["attempt"],
            "leaf_recall": report["leaf_recall"],
            "shadow_recall": report["shadow_recall"],
            "passed": report["passed"],
            "enabled": report["enabled"],
        })
    result = dict(after)
    result["label"] = after["class"]
    result.update({
        "sample": after,
        "changes": clean,
        "ledger_seq": entry["seq"],
        "ledger": dict(entry),
        "invalidated": invalidated,
        "recomputed": recomputed,
    })
    return result


# ---------------------------------------------------------------------------
# Ordered combined submission (correction + enable together)
# ---------------------------------------------------------------------------

def _coerce_step(raw: Any) -> dict | None:
    """Normalize one operation from the many payload shapes callers may use."""
    if isinstance(raw, str):
        if raw in ENABLE_KINDS:
            return {"kind": "enable", "candidate_code": None}
        if raw in CORRECTION_KINDS:
            return {"kind": "correct", "code": None, "changes": {}}
        return None
    if not isinstance(raw, dict):
        return None
    kind = (raw.get("type") or raw.get("action") or raw.get("op")
            or raw.get("kind") or raw.get("operation") or "")
    kind = str(kind).strip().lower()
    if kind in ENABLE_KINDS or (raw.get("enable") is True and not kind):
        code = (raw.get("candidate_code") or raw.get("candidate") or raw.get("candidate_id")
                or raw.get("code") or raw.get("id"))
        return {"kind": "enable", "candidate_code": code}
    if kind in CORRECTION_KINDS or "code" in raw and any(
            k in raw for k in ("label", "source_group", "vertical", "changes", "patch")):
        code = raw.get("code") or raw.get("sample_code") or raw.get("sample")
        changes = raw.get("changes") or raw.get("patch") or raw.get("fields") or {}
        if not isinstance(changes, dict):
            changes = {}
        for key in ("vertical", "horizontal", "red", "nir", "roughness", "label",
                    "source_group", "source", "group", "source_code",
                    "origin_group", "sample_group", "physical_source"):
            if key in raw and raw[key] is not None:
                changes.setdefault(key, raw[key])
        return {"kind": "correct", "code": code, "changes": changes}
    return None


def normalize_submission(payload: Any) -> list[dict]:
    """Turn any accepted submission body into an ordered canonical step list."""
    steps: list[dict] = []
    if isinstance(payload, list):
        for item in payload:
            step = _coerce_step(item)
            if step:
                steps.append(step)
        return steps
    if not isinstance(payload, dict):
        raise DomainError(422, "Submission body must be an object or a list of operations")
    for key in STEP_LIST_KEYS:
        if isinstance(payload.get(key), list):
            for item in payload[key]:
                step = _coerce_step(item)
                if step:
                    steps.append(step)
    if steps:
        return steps
    # Convenience shape: {"correction": {...}, "enable": {...}|true|"CODE"}
    correction = payload.get("correction") or payload.get("correct")
    enable = payload.get("enable") or payload.get("promote")
    if correction is not None:
        if isinstance(correction, dict):
            step = _coerce_step({"type": "correct", **correction})
        else:
            step = _coerce_step({"type": "correct", "code": correction})
        if step:
            steps.append(step)
    if enable is not None:
        if isinstance(enable, dict):
            step = _coerce_step({"type": "enable", **enable})
        elif isinstance(enable, str):
            step = {"kind": "enable", "candidate_code": enable}
        else:
            step = _coerce_step({"type": "enable",
                                 "candidate_code": payload.get("candidate_code")
                                                 or payload.get("candidate")})
        if step:
            steps.append(step)
    if not steps:
        raise DomainError(422, "Submission must contain correction and/or enable operations")
    return steps


def submit_ordered(conn, payload: Any, actor):
    """Apply a bundled correction+enable submission in ledger booking order."""
    lock_governance(conn)
    steps = normalize_submission(payload)
    results = []
    ledger_rows = []
    for index, step in enumerate(steps, start=1):
        if step["kind"] == "correct":
            if not step.get("code"):
                raise DomainError(422, f"Operation {index}: correction requires a sample code")
            result = correct_sample(conn, step["code"], step["changes"], actor, _lock=False)
            results.append({"order": index, "kind": "correct",
                           "code": step["code"], "result": result})
            ledger_rows.append(result["ledger"])
        else:
            code = step.get("candidate_code")
            if not code and isinstance(payload, dict):
                code = payload.get("candidate_code") or payload.get("candidate")
            if not code:
                raise DomainError(422, f"Operation {index}: enable requires a candidate code")
            report = enable_candidate(conn, code, actor, _lock=False)
            results.append({"order": index, "kind": "enable",
                           "candidate_code": code, "result": report})
            row = conn.execute(
                "SELECT seq,kind,candidate_code,sample_code,payload,actor,posted_at "
                "FROM model_ledger WHERE kind='candidate_enable' AND candidate_code=%s "
                "ORDER BY seq DESC LIMIT 1", (code,),
            ).fetchone()
            ledger_rows.append(dict(row) if row else None)
    final = None
    enabled = [r for r in results if r["kind"] == "enable"]
    if enabled:
        final = candidate_report(conn, enabled[-1]["candidate_code"])
    return {
        "status": "applied",
        "ordering": "ledger-seq",
        "steps": len(steps),
        "results": results,
        "ledger": ledger_rows,
        "final": final,
    }
