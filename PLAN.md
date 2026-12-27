# Plan: cut repeat shipping-execution tickets in WWT's supply chain support queue

Track: data (DA lens). Data: synthetic, fixed seed. No WWT ticket data is public.

## Who uses it at WWT

- **The analyst working the IT Shipping Execution queue in ServiceNow** (the Mumbai Analyst role in the
  job post). Every morning they pick tickets from a flat queue sorted by age, open each one, and trace the
  order through Oracle EBS, Oracle Cloud, OTM or a custom web app.
- **The supply chain IT / Oracle applications lead** who decides which recurring cause gets a permanent fix
  (a problem record) and which tickets need attention before they breach SLA.

## The one question

Which few root causes make up most of the shipping-execution queue, and which open tickets will breach SLA
if nobody looks at them today?

## Data model (synthetic, `generate_dataset.py`, seed 42)

| Table | Grain | Key columns |
|---|---|---|
| `tickets` | one ServiceNow-style incident, 1 Jul to 21 Dec 2026 | ticket_id, order_number, opened_at, resolved_at (blank if open), priority P1–P4, assignment_group (Oracle EBS, Oracle Cloud, OTM, Web apps), agent_category (the picklist, often "Other"), short_description, reassignments, sla_hours, breached |
| `orders` | one sales order and its flow through the systems | order_number, integration_centre (US, NL, IN, SG), integration_level (1–4), booked_at, otm_planned_at, pick_released_at, ship_confirmed_at, asn_sent_at, invoiced_at |
| `ticket_scores` | model output, one row per ticket | ticket_id, root_cause (predicted), confidence, breach_risk |
| `model_metrics` | model output | metric, value |

Shaped to public facts: four integration centres (US, Netherlands, India, Singapore) and integration levels
1–4 (wwt.com supply chain page); EBS / Oracle Cloud / OTM / custom web apps and the ServiceNow shipping
execution queue (the Analyst job post). Everything else (volumes, 12 root causes, resolve times, SLA hours)
is my assumption and is labelled so.

## Analysis

- **SQL (Neon, `sql/queries.sql`)**: cause ranking with RANK and GROUPING SETS per queue; top-5 share
  (headline); weekly trend with running share and LAG; repeat tickets on the same order within 7 days (LAG
  over order); order-flow funnel (median hours per step, orders with vs without a ticket); agent category vs
  root cause; breach rate by priority and cause; open-queue ageing buckets; the open queue for the screen;
  model metrics.
- **Python (`model/`)**:
  - Root cause from ticket text. Discovery: TF-IDF + KMeans (k = 12), purity checked. Routing: TF-IDF +
    logistic regression trained on 300 labelled tickets from Jul–Aug, tested on Sep–Dec, against a
    keyword-rule baseline. Below 0.45 confidence the ticket is "Needs a person".
  - SLA breach risk at open time: logistic regression on predicted cause, priority, group, after-hours,
    backlog at open and reassign-prone cause. Trained Jul–Oct, tested Nov–Dec, against the "flag every P1
    and P2" rule at the same flag rate.

## Prototype screen (`app/index.html`)

- Customer view: the analyst's ServiceNow-style queue console (a browser window, WWT name in the bar).
  "With root-cause triage": open tickets grouped by predicted cause with breach-risk flags, one group opened,
  then linked to one problem record. "Today": a flat queue by age, the same cause worked ticket by ticket.
  Queue filter recomputes everything.
- Team view: root causes ranked by volume, median resolve hours and breach rate, drill-down per queue (the
  Tableau screen), weekly top-5 share, model check, "Check the numbers".

## Three test scenarios that differ from the main data

1. A different seed (7): the top-5 share stays in the same band and both models still beat their baselines.
2. A ticket written with no known keywords ("pls help asap, customer chasing"): the classifier's confidence
   falls under the threshold and it goes to "Needs a person", not a wrong group.
3. The OTM queue only: the ranking changes (OTM causes on top), and a queue with no open at-risk tickets
   shows the empty state instead of a blank table.

## Headline number

Share of all tickets that are repeats of the top 5 root causes (predicted by the text model), from
`top5_share` in `sql/queries.sql`.
