"""Fit an RBF SVM to normalized polarization and spectral signatures."""
from hashlib import sha256
import json

from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.svm import SVC

from core.errors import DomainError
from domain.signatures import Label, features

MODEL_RANDOM_STATE = 4807
PROBABILITY_THRESHOLD = 0.79
GLARE_THRESHOLD = 0.80
RECALL_GATE = 0.90
MIN_CLASS_SAMPLES = 12


def rows_digest(rows):
    """Stable digest of the exact reference rows a model was fit on."""
    return sha256(json.dumps(rows, sort_keys=True, default=str).encode()).hexdigest()


def build_model(rows):
    """Fit the fixed RBF SVM pipeline on the supplied reference rows."""
    if any(sum(r["class"] == label for r in rows) < MIN_CLASS_SAMPLES for label in Label):
        raise DomainError(409, "Each optical class needs twelve reviewed samples")
    model = make_pipeline(
        StandardScaler(),
        SVC(kernel="rbf", C=2, probability=True, random_state=MODEL_RANDOM_STATE),
    )
    model.fit([features(row) for row in rows], [row["class"] for row in rows])
    return model


def score_rows(rows, frame):
    """Fit on ``rows`` and return class probabilities, training digest and count."""
    model = build_model(rows)
    values = model.predict_proba([features(frame)])[0]
    probabilities = {
        str(group): float(score)
        for group, score in zip(model.classes_, values, strict=True)
    }
    return probabilities, rows_digest(rows), len(rows)


def fit(conn, frame):
    """The original on-duty model: every reviewed spectral example."""
    rows = conn.execute("SELECT * FROM spectral_examples ORDER BY code").fetchall()
    return score_rows(rows, frame)
