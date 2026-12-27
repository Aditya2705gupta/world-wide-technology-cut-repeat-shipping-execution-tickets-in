"""Two small models on data/tickets.csv. Writes data/ticket_scores.csv and data/model_metrics.csv.

1. Root cause from the ticket's short description.
   - Discovery: TF-IDF + KMeans (k = 12). Purity says how cleanly the text splits into causes.
   - Routing: TF-IDF + logistic regression, trained on 300 tickets labelled from Jul–Aug, tested on Sep–Dec,
     against keyword rules an analyst would write first. Under MIN_CONFIDENCE the ticket goes to a person.
2. SLA breach risk at the moment a ticket opens: logistic regression on what is known then, trained on
   Jul–Oct, tested on Nov–Dec, against the rule "flag every P1 and P2", compared at the same flag rate.

`true_cause` in tickets.csv is the synthetic ground truth. It is used only to train on the 300 labelled
tickets and to score the models, never as an input.
"""
import re
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.cluster import KMeans
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_auc_score

from generate_dataset import CAUSES

MIN_CONFIDENCE = 0.45
NEEDS_PERSON = "needs_person"
LABELLED = 300
HOME = {k: v[1] for k, v in CAUSES.items()}   # the group each cause belongs in

# Keyword rules: the first rule that matches wins. This is the baseline.
RULES = [
    ("access_request", r"access|log in|role|responsibility"),
    ("carrier_rate_missing", r"\brate\b|lane"),
    ("freight_cost_interface", r"freight"),
    ("commercial_invoice", r"invoice|customs|export"),
    ("asn_not_transmitted", r"\basn\b|856|ship notice"),
    ("otm_release_not_sent", r"\botm\b|order release"),
    ("serial_mismatch", r"serial"),
    ("shipping_hold", r"\bhold\b"),
    ("backorder_reservation", r"backorder|reservation"),
    ("invalid_ship_to", r"address|ship.to|postal"),
    ("tracking_missing_portal", r"tracking|portal"),
    ("ship_confirm_interface", r"ship confirm|trip stop|\bits\b"),
]


def keyword_rule(text: str) -> str:
    t = text.lower()
    return next((cause for cause, rx in RULES if re.search(rx, t)), NEEDS_PERSON)


def _text_model(labelled: pd.DataFrame):
    vec = TfidfVectorizer(ngram_range=(1, 2), min_df=2, token_pattern=r"(?u)\b[a-zA-Z][a-zA-Z0-9-]+\b")
    clf = LogisticRegression(max_iter=2000, alpha=0.125)
    clf.fit(vec.fit_transform(labelled.short_description), labelled.true_cause)
    return vec, clf


def classify(tickets: pd.DataFrame, labelled: pd.DataFrame):
    vec, clf = _text_model(labelled)
    proba = clf.predict_proba(vec.transform(tickets.short_description))
    best = proba.argmax(1)
    conf = proba.max(1)
    cause = np.where(conf >= MIN_CONFIDENCE, clf.classes_[best], NEEDS_PERSON)
    return cause, conf


def cluster_purity(tickets: pd.DataFrame, k: int = 12) -> float:
    vec = TfidfVectorizer(min_df=3, stop_words="english", token_pattern=r"(?u)\b[a-zA-Z][a-zA-Z-]+\b")
    X = vec.fit_transform(tickets.short_description)
    labels = KMeans(n_clusters=k, n_init=10, random_state=0).fit_predict(X)
    hit = pd.crosstab(labels, tickets.true_cause).max(axis=1).sum()
    return hit / len(tickets)


def breach_features(t: pd.DataFrame) -> pd.DataFrame:
    opened = pd.to_datetime(t.opened_at)
    resolved = pd.to_datetime(t.resolved_at)
    # Open tickets in the same group when this one arrives (resolved later, or still open).
    backlog = np.zeros(len(t))
    for g, idx in t.groupby("assignment_group").groups.items():
        o, r = opened[idx].values, resolved[idx].fillna(pd.Timestamp.max).values
        backlog[[t.index.get_loc(i) for i in idx]] = [((o < x) & (r > x)).sum() for x in o]
    X = pd.get_dummies(pd.DataFrame({
        "cause": t.root_cause, "priority": t.priority, "group": t.assignment_group,
    }), dtype=float)
    X["after_hours"] = ((opened.dt.day_of_week >= 5) | (opened.dt.hour < 9) | (opened.dt.hour >= 19)).astype(float)
    X["backlog"] = backlog / 10
    X["wrong_group"] = (t.assignment_group != t.root_cause.map(HOME).fillna(t.assignment_group)).astype(float)
    return X


def run(data: Path = Path(__file__).resolve().parent.parent / "data") -> dict:
    t = pd.read_csv(data / "tickets.csv", keep_default_na=False, na_values={"resolved_at": [""], "breached": [""]})
    opened = pd.to_datetime(t.opened_at)
    early = t[opened < "2026-09-01"]
    labelled = early.sample(LABELLED, random_state=0)
    test = t[opened >= "2026-09-01"]

    t["root_cause"], t["confidence"] = classify(t, labelled)
    tc = t.loc[test.index]
    sent = tc.root_cause != NEEDS_PERSON
    rules = test.short_description.map(keyword_rule)

    X = breach_features(t)
    closed = t.breached.notna()
    train = closed & (opened < "2026-11-01")
    hold = closed & (opened >= "2026-11-01")
    y = t.breached.fillna(0).astype(int)
    lr = LogisticRegression(max_iter=3000).fit(X[train], y[train])
    t["breach_risk"] = lr.predict_proba(X)[:, 1].round(3)

    # Same flag rate as the P1/P2 rule: how many of the real breaches does each catch?
    yh = y[hold]
    rule_flag = t.priority[hold].isin(["P1", "P2"])
    rate = rule_flag.mean()
    cut = t.breach_risk[hold].quantile(1 - rate)
    model_flag = t.breach_risk[hold] >= cut

    metrics = {
        "labelled_tickets": LABELLED,
        "test_tickets": int(len(test)),
        "kmeans_purity_pct": round(100 * cluster_purity(t), 1),
        "keyword_accuracy_pct": round(100 * (rules == test.true_cause).mean(), 1),
        "model_accuracy_pct": round(100 * (tc.root_cause == test.true_cause).mean(), 1),
        "model_accuracy_routed_pct": round(100 * (tc.root_cause[sent] == test.true_cause[sent]).mean(), 1),
        "needs_person_pct": round(100 * (~sent).mean(), 1),
        "breach_train_tickets": int(train.sum()),
        "breach_test_tickets": int(hold.sum()),
        "breach_rate_test_pct": round(100 * yh.mean(), 1),
        "flag_rate_pct": round(100 * rate, 1),
        "rule_breaches_caught_pct": round(100 * yh[rule_flag].sum() / yh.sum(), 1),
        "model_breaches_caught_pct": round(100 * yh[model_flag].sum() / yh.sum(), 1),
        "rule_auc": round(roc_auc_score(yh, t.priority[hold].map({"P1": 4, "P2": 3, "P3": 2, "P4": 1})), 3),
        "model_auc": round(roc_auc_score(yh, t.breach_risk[hold]), 3),
    }
    t[["ticket_id", "root_cause", "confidence", "breach_risk"]].assign(confidence=t.confidence.round(3)) \
        .to_csv(data / "ticket_scores.csv", index=False)
    pd.DataFrame(metrics.items(), columns=["metric", "value"]).to_csv(data / "model_metrics.csv", index=False)
    return metrics


if __name__ == "__main__":
    for k, v in run().items():
        print(f"{k}: {v}")
