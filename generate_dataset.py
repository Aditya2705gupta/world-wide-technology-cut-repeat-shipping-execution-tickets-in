"""Synthetic ServiceNow-style shipping-execution tickets and the Oracle order flow behind them. Fixed seed.

Shaped to public facts (RESEARCH.md):
- the Analyst (Mumbai) post: troubleshoot the IT Shipping Execution queue in ServiceNow, data flows across
  Oracle EBS, Oracle Cloud and custom web applications, SQL for data mining (talentbridge.cisco.com/en/job/analyst-58093)
- integration centres in the US, the Netherlands, India and Singapore, and integration levels 1 to 4
  (wwt.com/service/supply-chain-and-integration-services/overview)
Everything else (volumes, the 12 root causes, resolve times, SLA hours) is my assumption.

Writes data/orders.csv and data/tickets.csv, then runs model/run.py, which writes data/ticket_scores.csv and
data/model_metrics.csv from them.
"""
import bisect
import csv
import math
import random
from datetime import datetime, timedelta
from pathlib import Path

SEED = 42
DATA = Path(__file__).parent / "data"
START = datetime(2026, 7, 1)
NOW = datetime(2026, 12, 21, 10, 0)   # the queue snapshot the prototype shows
SLA_HOURS = {"P1": 6, "P2": 16, "P3": 48, "P4": 96}   # assumption: calendar hours to resolve
GROUPS = ["Oracle EBS", "Oracle Cloud", "OTM", "Web apps"]
CENTRES = [("US", .55), ("NL", .2), ("IN", .13), ("SG", .12)]
STEPS = ["booked_at", "otm_planned_at", "pick_released_at", "ship_confirmed_at", "asn_sent_at", "invoiced_at"]

# code: (share of tickets, home group, median hours to resolve, step it blocks, agent picklist, chance of a
# repeat on the same order, short descriptions). {o} order, {d} delivery, {c} carrier, {s} site.
CAUSES = {
    "ship_confirm_interface": (.17, "Oracle EBS", 20, "ship_confirmed_at", "Shipping", .22, [
        "Ship confirm failed for delivery {d}, interface trip stop error",
        "ITS error on delivery {d}, order {o} not ship confirmed",
        "Delivery {d} stuck in staged status after ship confirm",
        "Interface trip stop completed with error for {o}",
        "ship confirm not going thru for {d} pls check",
        "Order {o} pick confirmed but delivery {d} will not close",
    ]),
    "otm_release_not_sent": (.14, "OTM", 26, "otm_planned_at", "Integration", .18, [
        "Order release for {o} not received in OTM",
        "OTM shipment not planned, order {o} missing in OTM",
        "Order {o} booked in EBS but no order release in OTM",
        "Integration to OTM failed for {o}, release not sent",
        "{o} not showing in OTM planning workbench",
        "OTM order release stuck in error queue for {o}",
    ]),
    "asn_not_transmitted": (.11, "Oracle Cloud", 14, "asn_sent_at", "Integration", .15, [
        "ASN not sent to customer for delivery {d}",
        "EDI 856 failed for order {o}, customer did not get ASN",
        "Advance ship notice missing for {o}",
        "Customer says no ASN received for shipment {d}",
        "856 outbound error for {o}, please resend",
    ]),
    "shipping_hold": (.10, "Oracle EBS", 6, "pick_released_at", "Order management", .05, [
        "Order {o} on shipping hold, cannot pick release",
        "Line on credit check hold for {o}, needs release",
        "Hold on order {o} blocking pick release",
        "Cannot release {o}, hold applied at line level",
        "{o} stuck, hold not released after approval",
    ]),
    "serial_mismatch": (.09, "Oracle EBS", 18, "ship_confirmed_at", "Shipping", .12, [
        "Serial numbers mismatch at ship confirm for {o}",
        "Serial number not found in subinventory, delivery {d}",
        "Rack serials scanned at {s} do not match EBS for {o}",
        "Serial validation error on delivery {d}",
        "Wrong serials on {o}, ship confirm rejected",
    ]),
    "tracking_missing_portal": (.08, "Web apps", 10, None, "Other", .04, [
        "Tracking number not showing in customer portal for {o}",
        "Customer cannot see tracking for {o} in My WWT",
        "Shipment {d} shipped via {c} but no tracking on portal",
        "Portal shows order {o} not shipped, it shipped yesterday",
        "{c} tracking missing on web app for {o}",
    ]),
    "invalid_ship_to": (.06, "Oracle Cloud", 5, "ship_confirmed_at", "Order management", .03, [
        "Invalid ship-to address on {o}",
        "Ship to location missing postal code for {o}",
        "Address validation failed for delivery {d}",
        "{c} rejected shipment {d}, bad address",
    ]),
    "commercial_invoice": (.05, "Oracle Cloud", 16, "ship_confirmed_at", "Shipping", .06, [
        "Commercial invoice not generated for {o}",
        "Export docs missing for international shipment {d}",
        "Customs paperwork not printing for {o} at {s}",
        "Pro forma invoice blank for delivery {d}",
    ]),
    "freight_cost_interface": (.05, "Oracle EBS", 30, "invoiced_at", "Other", .03, [
        "Freight cost not interfaced to AR for {o}",
        "Freight charges missing on invoice for {o}",
        "{o} invoiced without freight, OTM cost not passed",
        "Freight cost interface error on delivery {d}",
    ]),
    "backorder_reservation": (.05, "Oracle EBS", 12, "pick_released_at", "Order management", .04, [
        "Reservation lost, line backordered for {o}",
        "Order {o} backordered though stock on hand at {s}",
        "Pick release backordered {o}, reservation missing",
        "{o} line split and backordered after release",
    ]),
    "carrier_rate_missing": (.05, "OTM", 34, "otm_planned_at", "Integration", .04, [
        "No rate found for {c} lane on {o}",
        "OTM cannot plan {o}, carrier rate missing",
        "Rate record expired for {c}, shipments not planning",
        "Lane {s} to customer has no {c} rate in OTM",
    ]),
    "access_request": (.05, "Web apps", 8, None, "Access", 0, [
        "Need shipping responsibility in EBS",
        "Access to shipping execution web app required",
        "Please add me to the OTM planner role",
        "Cannot log in to shipping dashboard",
    ]),
}
NAMES = {
    "ship_confirm_interface": "Ship confirm stuck on interface trip stop",
    "otm_release_not_sent": "Order release not sent to OTM",
    "asn_not_transmitted": "ASN (EDI 856) not sent",
    "shipping_hold": "Hold blocking pick release",
    "serial_mismatch": "Serial numbers don't match at ship confirm",
    "tracking_missing_portal": "Tracking missing on the customer portal",
    "invalid_ship_to": "Invalid ship-to address",
    "commercial_invoice": "Export documents not generated",
    "freight_cost_interface": "Freight cost not passed to AR",
    "backorder_reservation": "Reservation lost, line backordered",
    "carrier_rate_missing": "Carrier rate missing in OTM",
    "access_request": "Access request",
    "needs_person": "Needs a person to read",
}
# What the requester sees downstream: it names words from other causes, which is what trips keyword rules.
SYMPTOMS = {
    "ship_confirm_interface": ["portal still shows not shipped", "no tracking generated yet", "customer asking for ASN", "invoice not created"],
    "otm_release_not_sent": ["no carrier assigned", "cannot pick release", "shipment not planned"],
    "asn_not_transmitted": ["delivery is ship confirmed in EBS", "tracking sent but no ASN", "customer receiving dock refusing"],
    "shipping_hold": ["delivery not created", "customer asking for tracking", "OTM shows nothing"],
    "serial_mismatch": ["rack built and ready to ship", "delivery stuck in staged", "ASN cannot go out"],
    "tracking_missing_portal": ["ship confirmed in EBS", "carrier picked up", "customer says no ASN either"],
    "invalid_ship_to": ["ship confirm failed", "label will not print", "carrier rejected"],
    "commercial_invoice": ["ship confirm done", "shipment held at dock", "Importer of Record country"],
    "freight_cost_interface": ["invoice sent to customer", "OTM shows the cost", "AR team asking"],
    "backorder_reservation": ["stock on hand in subinventory", "pick release ran", "no delivery created"],
    "carrier_rate_missing": ["order release received", "shipment not planned", "freight cost blank"],
    "access_request": ["new joiner", "role expired", ""],
}
NOISE = ["urgent", "pls help", "customer waiting", "high priority", "escalated by account team", "", "", "", "", ""]
CARRIERS = ["UPS", "FedEx", "DHL", "XPO", "Blue Dart"]
SITES = {"US": "STL", "NL": "AMS", "IN": "BOM", "SG": "SIN"}


def _pick(rng, pairs):
    x, acc = rng.random(), 0.0
    for k, w in pairs:
        acc += w
        if x < acc:
            return k
    return pairs[-1][0]


def _ts(t):
    return t.strftime("%Y-%m-%d %H:%M") if t else ""


def _typo(rng, s):
    # shortcut: one dropped letter in 10% of tickets stands in for real typing noise
    if rng.random() < .1 and len(s) > 12:
        i = rng.randrange(4, len(s) - 4)
        if s[i].isalpha():
            return s[:i] + s[i + 1:]
    return s


def generate(seed: int = SEED, out: Path = DATA, score: bool = True) -> Path:
    rng = random.Random(seed)
    out.mkdir(exist_ok=True)
    days = (NOW - START).days

    # Orders: ~120 a day booked, each moving through the six steps in hours.
    orders = []
    for n in range(days * 120):
        centre = _pick(rng, CENTRES)
        booked = START + timedelta(minutes=rng.randrange(days * 1440))
        gaps = [rng.uniform(.5, 4), rng.uniform(4, 30), rng.uniform(2, 20 + 20 * rng.random()), rng.uniform(.2, 3), rng.uniform(6, 30)]
        level = _pick(rng, [(1, .45), (2, .25), (3, .2), (4, .1)])
        gaps[2] *= 1 + .5 * (level - 1)   # assumption: kitting, imaging and rack builds take longer to ship
        orders.append({"order_number": f"SO{4100000 + n}", "integration_centre": centre, "integration_level": level,
                       "times": [booked], "gaps": gaps})
    orders.sort(key=lambda o: o["times"][0])
    for n, o in enumerate(orders):
        o["order_number"] = f"SO{4100000 + n}"
        for g in o["gaps"]:
            o["times"].append(o["times"][-1] + timedelta(hours=g))
    booked = [o["times"][0] for o in orders]

    # Tickets: ~35 a weekday, ~10 a weekend day, each on one order.
    cause_pairs = [(k, v[0]) for k, v in CAUSES.items()]
    tickets, backlog = [], {g: [] for g in GROUPS}
    raw = []
    for d in range(days + 1):
        day = START + timedelta(days=d)
        for _ in range(rng.randint(28, 42) if day.weekday() < 5 else rng.randint(7, 13)):
            t = day + timedelta(minutes=rng.randrange(1440))
            if t < NOW:
                raw.append((t, _pick(rng, cause_pairs), None))
    raw.sort()
    i, tid = 0, 0
    while i < len(raw):
        opened, cause, order = raw[i]
        i += 1
        share, home, med, step, cat, rep, texts = CAUSES[cause]
        if order is None:   # an order booked in the 3 days before the ticket
            hi = bisect.bisect_left(booked, opened)
            lo = bisect.bisect_left(booked, opened - timedelta(days=3))
            order = orders[rng.randrange(lo, hi)] if hi > lo else orders[0]
        pri = _pick(rng, [("P1", .05), ("P2", .2), ("P3", .55), ("P4", .2)])
        if cause == "access_request":
            pri = _pick(rng, [("P3", .5), ("P4", .5)])
        reassign = 0
        group = home
        if rng.random() < .28:   # assumption: about a quarter of tickets land in the wrong group first
            group = rng.choice([g for g in GROUPS if g != home])
            reassign = 1 + (rng.random() < .3)
        after_hours = opened.weekday() >= 5 or not 9 <= opened.hour < 19
        open_in_group = sum(1 for r in backlog[home] if r > opened)
        hours = med * math.exp(rng.gauss(0, .7))
        hours *= {"P1": .25, "P2": .45, "P3": 1, "P4": 1.6}[pri]
        hours *= 1.55 ** reassign * (1.4 if after_hours else 1) * (1 + .01 * open_in_group)
        resolved = opened + timedelta(hours=hours)
        backlog[home].append(resolved)
        text = rng.choice(texts).format(o=order["order_number"], d=f"{rng.randrange(8800000, 8999999)}",
                                        c=rng.choice(CARRIERS), s=SITES[order["integration_centre"]])
        extra = [rng.choice(SYMPTOMS[cause]) if rng.random() < .6 else "", rng.choice(NOISE)]
        if rng.random() < .5:
            extra.reverse()
        text = _typo(rng, ", ".join([text, *[e for e in extra if e]]))
        if rng.random() < .35:   # some requesters lead with the symptom
            parts = text.split(", ")
            text = ", ".join(parts[1:] + parts[:1]) if len(parts) > 1 else text
        if rng.random() < .03:   # vague tickets nobody can classify from the text
            text = rng.choice(["pls help asap, customer chasing", "Issue with order " + order["order_number"], "shipment problem, see attached", "Not working since morning"])
        agent_cat = "Other" if rng.random() < .3 else cat
        tid += 1
        tickets.append({
            "ticket_id": f"INC{3200000 + tid}", "order_number": order["order_number"], "opened_at": _ts(opened),
            "resolved_at": _ts(resolved if resolved <= NOW else None), "priority": pri, "assignment_group": group,
            "agent_category": agent_cat, "short_description": text, "reassignments": reassign,
            "sla_hours": SLA_HOURS[pri], "breached": int(hours > SLA_HOURS[pri]) if resolved <= NOW else "",
            "true_cause": cause,
        })
        if step:   # the blocked step and every later one wait for the fix
            k = STEPS.index(step)
            if order["times"][k] < resolved:
                shift = resolved - order["times"][k] + timedelta(hours=rng.uniform(.2, 2))
                order["times"][k:] = [x + shift for x in order["times"][k:]]
        if rng.random() < rep:   # the same cause comes back on the same order a few days later
            again = opened + timedelta(hours=hours + rng.uniform(4, 120))
            if again < NOW:
                raw.append((again, cause, order))
                raw[i:] = sorted(raw[i:], key=lambda r: r[0])

    with (out / "orders.csv").open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["order_number", "integration_centre", "integration_level", *STEPS])
        for o in orders:
            w.writerow([o["order_number"], o["integration_centre"], o["integration_level"],
                        *[_ts(x if x <= NOW else None) for x in o["times"]]])
    with (out / "causes.csv").open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["root_cause", "cause_name", "home_group", "blocks_step"])
        for k, name in NAMES.items():
            c = CAUSES.get(k)
            w.writerow([k, name, c[1] if c else "", (c[3] or "") if c else ""])
    path = out / "tickets.csv"
    with path.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(tickets[0]))
        w.writeheader()
        w.writerows(tickets)
    if score:
        from model.run import run
        run(out)
    return path


if __name__ == "__main__":
    print(f"wrote {generate()}")
