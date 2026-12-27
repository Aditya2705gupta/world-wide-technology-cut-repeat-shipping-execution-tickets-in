-- Every query starts with "-- name: <query_name>". helpers.py runs them by name.
-- Postgres (Neon). Tables: tickets, orders, ticket_scores (model output), model_metrics, causes. Times are text in
-- the CSVs, so they are cast with ::timestamp. The queue snapshot is 2026-12-21 10:00.

-- name: cause_ranking
-- Root causes ranked by volume, with resolve time and breach rate, for every queue and for all queues.
WITH t AS (
  SELECT k.assignment_group, s.root_cause, k.breached, s.breach_risk,
         EXTRACT(EPOCH FROM k.resolved_at::timestamp - k.opened_at::timestamp) / 3600 AS hours
  FROM tickets k JOIN ticket_scores s USING (ticket_id)
), g AS (
  SELECT COALESCE(assignment_group, 'All queues') AS queue, root_cause, COUNT(*) AS tickets,
         ROUND(PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY hours)::numeric, 1) AS median_hours,
         ROUND(100 * AVG(breached)::numeric, 1) AS breach_rate_pct,
         ROUND(100 * AVG(breach_risk)::numeric, 1) AS avg_risk_pct
  FROM t
  GROUP BY GROUPING SETS ((assignment_group, root_cause), (root_cause))
)
SELECT g.queue, g.root_cause, c.cause_name, g.tickets,
       ROUND(100.0 * g.tickets / SUM(g.tickets) OVER (PARTITION BY g.queue), 1) AS share_pct,
       g.median_hours, g.breach_rate_pct, g.avg_risk_pct,
       RANK() OVER (PARTITION BY g.queue ORDER BY g.tickets DESC, g.root_cause) AS rank
FROM g JOIN causes c USING (root_cause)
ORDER BY g.queue, rank;

-- name: top5_share
-- The headline: share of all tickets that come from the five biggest root causes.
WITH c AS (
  SELECT root_cause, COUNT(*) AS n, RANK() OVER (ORDER BY COUNT(*) DESC, root_cause) AS r
  FROM ticket_scores WHERE root_cause <> 'needs_person' GROUP BY root_cause
), tot AS (
  SELECT COUNT(*) AS all_tickets,
         COUNT(DISTINCT date_trunc('month', opened_at::timestamp)) AS months
  FROM tickets
)
SELECT SUM(n) FILTER (WHERE r <= 5) AS top5_tickets, tot.all_tickets,
       ROUND(100.0 * SUM(n) FILTER (WHERE r <= 5) / tot.all_tickets, 1) AS top5_share_pct,
       STRING_AGG(root_cause, ',' ORDER BY r) FILTER (WHERE r <= 5) AS top5,
       tot.months
FROM c, tot
GROUP BY tot.all_tickets, tot.months;

-- name: weekly_top5
-- Tickets per full week, the top-5 causes against the rest, with the change on last week and a running share.
WITH top AS (
  SELECT root_cause FROM ticket_scores WHERE root_cause <> 'needs_person'
  GROUP BY root_cause ORDER BY COUNT(*) DESC, root_cause LIMIT 5
), w AS (
  SELECT date_trunc('week', k.opened_at::timestamp)::date AS week, COUNT(*) AS tickets,
         COUNT(*) FILTER (WHERE s.root_cause IN (SELECT root_cause FROM top)) AS top5
  FROM tickets k JOIN ticket_scores s USING (ticket_id)
  WHERE k.opened_at::timestamp >= '2026-07-06' AND k.opened_at::timestamp < '2026-12-21'
  GROUP BY 1
)
SELECT week, tickets, top5, tickets - top5 AS other,
       top5 - LAG(top5) OVER (ORDER BY week) AS top5_change,
       ROUND(100.0 * SUM(top5) OVER (ORDER BY week) / SUM(tickets) OVER (ORDER BY week), 1) AS running_top5_share_pct
FROM w ORDER BY week;

-- name: repeat_same_order
-- A repeat: the same order had a ticket for the same cause in the 7 days before.
WITH t AS (
  SELECT s.root_cause, k.opened_at::timestamp AS opened,
         LAG(k.opened_at::timestamp) OVER (PARTITION BY k.order_number, s.root_cause ORDER BY k.opened_at::timestamp) AS prev
  FROM tickets k JOIN ticket_scores s USING (ticket_id)
  WHERE s.root_cause <> 'needs_person'
)
SELECT t.root_cause, c.cause_name, COUNT(*) AS tickets,
       COUNT(*) FILTER (WHERE opened - prev <= INTERVAL '7 days') AS repeats,
       ROUND(100.0 * COUNT(*) FILTER (WHERE opened - prev <= INTERVAL '7 days') / COUNT(*), 1) AS repeat_pct
FROM t JOIN causes c USING (root_cause)
GROUP BY t.root_cause, c.cause_name
ORDER BY repeats DESC, tickets DESC;

-- name: order_flow_funnel
-- Orders booked before 1 Dec: how many reach each step and the median hours from the step before,
-- for orders that raised a ticket and orders that did not.
WITH o AS (
  SELECT o.*, EXISTS (SELECT 1 FROM tickets k WHERE k.order_number = o.order_number) AS has_ticket
  FROM orders o WHERE o.booked_at::timestamp < '2026-12-01'
), s AS (
  SELECT has_ticket, 1 AS step_no, 'Booked in EBS' AS step, booked_at::timestamp AS at, NULL::timestamp AS prev FROM o
  UNION ALL SELECT has_ticket, 2, 'Planned in OTM', otm_planned_at::timestamp, booked_at::timestamp FROM o
  UNION ALL SELECT has_ticket, 3, 'Pick released', pick_released_at::timestamp, otm_planned_at::timestamp FROM o
  UNION ALL SELECT has_ticket, 4, 'Ship confirmed', ship_confirmed_at::timestamp, pick_released_at::timestamp FROM o
  UNION ALL SELECT has_ticket, 5, 'ASN sent', asn_sent_at::timestamp, ship_confirmed_at::timestamp FROM o
  UNION ALL SELECT has_ticket, 6, 'Invoiced', invoiced_at::timestamp, asn_sent_at::timestamp FROM o
)
SELECT step_no, step, has_ticket, COUNT(at) AS orders_reached,
       ROUND(PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY EXTRACT(EPOCH FROM at - prev) / 3600)::numeric, 1) AS median_hours_from_prev
FROM s
GROUP BY step_no, step, has_ticket
ORDER BY has_ticket, step_no;

-- name: category_vs_cause
-- What the picklist says against the cause in the text: how often the requester picked "Other".
SELECT s.root_cause, c.cause_name, COUNT(*) AS tickets,
       MODE() WITHIN GROUP (ORDER BY k.agent_category) AS usual_category,
       ROUND(100.0 * COUNT(*) FILTER (WHERE k.agent_category = 'Other') / COUNT(*), 1) AS other_pct,
       ROUND(100.0 * COUNT(*) FILTER (WHERE k.assignment_group <> c.home_group) / COUNT(*), 1) AS wrong_group_pct
FROM tickets k JOIN ticket_scores s USING (ticket_id) JOIN causes c USING (root_cause)
GROUP BY s.root_cause, c.cause_name
ORDER BY tickets DESC;

-- name: breach_by_priority
-- SLA breach rate by priority, for tickets that landed in the right group first and those reassigned.
SELECT priority, MAX(sla_hours) AS sla_hours, COUNT(*) AS closed_tickets,
       ROUND(100 * AVG(breached)::numeric, 1) AS breach_rate_pct,
       ROUND(100 * AVG(breached) FILTER (WHERE reassignments = 0)::numeric, 1) AS breach_pct_right_group,
       ROUND(100 * AVG(breached) FILTER (WHERE reassignments > 0)::numeric, 1) AS breach_pct_reassigned
FROM tickets
WHERE resolved_at IS NOT NULL
GROUP BY priority
ORDER BY priority;

-- name: open_queue
-- The open queue at the snapshot, with the predicted cause, its confidence, breach risk and SLA time left.
SELECT k.ticket_id, k.order_number, k.opened_at, k.priority, k.assignment_group, k.agent_category,
       k.short_description, s.root_cause, c.cause_name, c.home_group, s.confidence, s.breach_risk,
       ROUND((EXTRACT(EPOCH FROM TIMESTAMP '2026-12-21 10:00' - k.opened_at::timestamp) / 3600)::numeric, 1) AS age_hours,
       k.sla_hours,
       ROUND((k.sla_hours - EXTRACT(EPOCH FROM TIMESTAMP '2026-12-21 10:00' - k.opened_at::timestamp) / 3600)::numeric, 1) AS sla_hours_left
FROM tickets k JOIN ticket_scores s USING (ticket_id) JOIN causes c USING (root_cause)
WHERE k.resolved_at IS NULL
ORDER BY k.opened_at;

-- name: open_ageing
-- Open tickets by age, and how many are already past SLA.
WITH a AS (
  SELECT EXTRACT(EPOCH FROM TIMESTAMP '2026-12-21 10:00' - opened_at::timestamp) / 3600 AS age, sla_hours
  FROM tickets WHERE resolved_at IS NULL
)
SELECT CASE WHEN age < 8 THEN '1. Under 8 hours' WHEN age < 24 THEN '2. 8 to 24 hours'
            WHEN age < 72 THEN '3. 1 to 3 days' ELSE '4. Over 3 days' END AS age_band,
       COUNT(*) AS open_tickets, COUNT(*) FILTER (WHERE age > sla_hours) AS past_sla
FROM a GROUP BY 1 ORDER BY 1;

-- name: model_check
-- The two models against their baselines (from model/run.py).
SELECT metric, value FROM model_metrics;
