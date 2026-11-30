"""Fit an RBF SVM to normalized polarization and spectral signatures."""
from hashlib import sha256
import json
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.svm import SVC

from core.errors import DomainError
from domain.signatures import Label,features


def fit(conn,frame):
    rows=conn.execute("SELECT * FROM spectral_examples ORDER BY code").fetchall()
    if any(sum(r["class"]==label for r in rows)<12 for label in Label):
        raise DomainError(409,"Each optical class needs twelve reviewed samples")
    model=make_pipeline(StandardScaler(),SVC(kernel="rbf",C=2,probability=True,random_state=4807))
    model.fit([features(row) for row in rows],[row["class"] for row in rows])
    values=model.predict_proba([features(frame)])[0]
    p={str(group):float(score) for group,score in zip(model.classes_,values,strict=True)}
    return p,sha256(json.dumps(rows,sort_keys=True).encode()).hexdigest(),len(rows)
