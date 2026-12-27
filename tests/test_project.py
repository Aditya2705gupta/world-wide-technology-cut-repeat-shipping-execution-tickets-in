import os
import sys
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))
from generate_dataset import generate  # noqa: E402
from helpers import load, queries, run  # noqa: E402
from model.run import LABELLED, NEEDS_PERSON, classify  # noqa: E402

needs_db = pytest.mark.skipif(not os.environ.get("DATABASE_URL") and not (ROOT / ".env").exists(),
                              reason="needs DATABASE_URL (Neon)")


def metrics(data: Path) -> dict:
    return dict(pd.read_csv(data / "model_metrics.csv").values)


def test_data_reproduces():
    assert generate().read_text() == generate().read_text()


def test_queries_are_named():
    assert queries(), "sql/queries.sql has no '-- name:' queries"


def test_every_ticket_scored_once():
    t = pd.read_csv(ROOT / "data" / "tickets.csv")
    s = pd.read_csv(ROOT / "data" / "ticket_scores.csv")
    assert list(s.ticket_id) == list(t.ticket_id)
    assert s.breach_risk.between(0, 1).all()


def test_models_beat_their_baselines():
    m = metrics(ROOT / "data")
    assert m["model_accuracy_pct"] > m["keyword_accuracy_pct"]
    assert m["model_breaches_caught_pct"] > m["rule_breaches_caught_pct"]
    assert m["model_auc"] > m["rule_auc"]


def test_scenario_other_seed(tmp_path):
    """Scenario 1: a different seed keeps the top-5 share in band and both models ahead."""
    generate(seed=7, out=tmp_path)
    m = metrics(tmp_path)
    assert m["model_accuracy_pct"] > m["keyword_accuracy_pct"]
    assert m["model_breaches_caught_pct"] > m["rule_breaches_caught_pct"]
    s = pd.read_csv(tmp_path / "ticket_scores.csv")
    top5 = s[s.root_cause != NEEDS_PERSON].root_cause.value_counts().head(5).sum() / len(s)
    assert 0.55 < top5 < 0.68


def test_scenario_vague_ticket_goes_to_a_person():
    """Scenario 2: text with no cause in it is not routed to a guessed group."""
    t = pd.read_csv(ROOT / "data" / "tickets.csv")
    labelled = t[pd.to_datetime(t.opened_at) < "2026-09-01"].sample(LABELLED, random_state=0)
    probe = pd.DataFrame({"short_description": ["pls help asap, customer chasing", "Not working since morning",
                                                "Ship confirm failed for delivery 8812345, interface trip stop error"]})
    cause, conf = classify(probe, labelled)
    assert list(cause[:2]) == [NEEDS_PERSON, NEEDS_PERSON]
    assert cause[2] == "ship_confirm_interface"


@needs_db
def test_every_query_runs_on_neon():
    generate()
    load()
    for name in queries():
        assert len(run(name)), f"{name} returned no rows"


@needs_db
def test_headline_matches_pandas():
    s = pd.read_csv(ROOT / "data" / "ticket_scores.csv")
    top5 = s[s.root_cause != NEEDS_PERSON].root_cause.value_counts().head(5).sum()
    row = run("top5_share").iloc[0]
    assert int(row.top5_tickets) == top5 and int(row.all_tickets) == len(s)


@needs_db
def test_scenario_otm_queue_ranks_differently():
    """Scenario 3: the OTM drill-down puts an OTM cause first, not the overall leader."""
    r = run("cause_ranking")
    assert r[(r.queue == "OTM") & (r["rank"] == 1)].root_cause.item() in {"otm_release_not_sent", "carrier_rate_missing"}
    assert r[(r.queue == "All queues") & (r["rank"] == 1)].root_cause.item() == "ship_confirm_interface"
