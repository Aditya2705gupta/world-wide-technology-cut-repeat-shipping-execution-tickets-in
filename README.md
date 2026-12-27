# Find the five causes behind most of WWT's shipping-execution tickets

An independent project on **World Wide Technology**, built with public information by Aditya Gupta, B.Tech, NSUT.
It is not affiliated with or endorsed by World Wide Technology.

**Live prototype:** https://world-wide-technology-cut-repeat-sh.vercel.app  ·  **Report:** [report/report.pdf](report/report.pdf)

> Synthetic data, generated to match public facts. Findings are illustrative, not the company's real numbers.

![Root causes ranked by tickets, top 5 in blue](report/cause_ranking.png)

## Problem

WWT's current Analyst post in Mumbai describes the job as troubleshooting tickets in the **IT Shipping
Execution queue in ServiceNow**, analysing data flows across **Oracle EBS, Oracle Cloud and custom web
applications**, and using **SQL for data mining** ([job post](http://talentbridge.cisco.com/en/job/analyst-58093)).
That queue sits behind a large physical operation: integration centres in the US, the Netherlands, India
and Singapore ([wwt.com](https://www.wwt.com/service/supply-chain-and-integration-services/overview)) and over
800,000 integrated systems shipped a year ([wwt.com blog](https://www.wwt.com/blog/global-tariffs-why-wwt-is-built-to-help)).

A queue worked one ticket at a time, oldest first, fixes each ticket but not the cause. When the same
interface error or the same missing OTM order release comes back, it is traced again from scratch. This
project asks how much of the queue is those repeats, and which open tickets will breach SLA today.

## The customer

The person who feels this is the analyst working the queue, and behind them the supply chain IT / Oracle
applications lead who decides what gets a permanent fix. There was no app to walk through (WWT's queue is
internal), so the journey comes from the job post in `RESEARCH.md`:

1. A ticket arrives in ServiceNow. The requester picks a category from a short picklist; in this sample
   39.5% of tickets are filed as "Other".
2. It lands in an assignment group. In this sample 29% land in the wrong group first, and a reassigned P3
   ticket breaches SLA 42.4% of the time against 21.1% when it lands right.
3. The analyst opens the oldest ticket and traces the order through EBS, OTM and the web apps to find the
   cause.
4. They fix that one ticket. The next ticket down the list is often the same cause on another order.

Where it hurts: step 3 is repeated for every ticket of the same cause, and nothing in the list says which
ticket will breach next. WWT's own employees say the same about order operations work: "Training - Really bad
in order ops." ([Glassdoor](https://www.glassdoor.com/Reviews/Employee-Review-World-Wide-Technology-E9553-RVW57908942.htm)),
and reviewers describe small teams carrying heavy workloads with "always busy" pressure
([Glassdoor pay reviews](https://www.glassdoor.com/Reviews/World-Wide-Technology-pay-Reviews-EI_IE9553.0,21_KH22,25.htm)).
A queue grouped by cause is also a training aid: a new analyst sees the known causes before tracing anything.

## Product thinking

- **Why this first:** the job post names this queue as the core of the role, and repeats are the one cost
  the analyst can see but a flat queue hides.
- **Success metric:** share of tickets from the top 5 causes, falling month on month as causes get fixed at
  source (61.5% today in this sample).
- **Guardrail:** SLA breach rate on everything else must not rise while the team works problem records.
- **Smallest version worth shipping:** a nightly job that writes the predicted cause and breach risk into
  two ServiceNow fields, plus one list view grouped by cause. No new app.
- **Trade-off:** the text model routes only when it is at least 45% sure. That sends 4.8% of tickets to a
  person instead of guessing, which keeps routed tickets 98.4% right. I chose fewer wrong routes over full
  automation, because a wrong route is exactly what causes reassignments and breaches.
- **What to test next:** run the model in shadow mode for two weeks on the real queue and compare its cause
  with the resolver's close notes before it routes anything.

## Business questions

- Which root causes raise most shipping-execution tickets, and how long do they take to fix?
- How many tickets are repeats of the same cause on the same order?
- Where in the order flow (EBS booking, OTM planning, pick release, ship confirm, ASN, invoice) do ticketed
  orders wait?
- Can the ticket text name the cause better than keyword rules?
- Which open tickets will breach SLA, and is that better than flagging every P1 and P2?

## Findings

1. **5 root causes raise 61.5% of tickets** (3,367 of 5,475, Jul to Dec 2026). The top two, ship confirm
   stuck on interface trip stop and order release not sent to OTM, are 1,828 tickets (33.4%) on their own.
2. **Repeats are concentrated in those causes.** 505 of the 3,367 top-5 tickets are a repeat of the same
   cause on the same order within 7 days; the top two alone have 345.
3. **The big causes are also the slow ones.** Ship confirm tickets take 31.9 hours to resolve (median) and
   39.7% breach SLA; OTM order release tickets take 39.7 hours and 45.7% breach. Holds are fast (9.1 hours,
   2.0%).
4. **The order flow waits at ship confirm.** For orders that raised a ticket, pick release to ship confirm
   takes 28.6 hours (median) against 20.3 hours for orders without one.
5. **The picklist doesn't say the cause; the text does.** On 3,477 Sep–Dec tickets, keyword rules name the
   right cause 80.2% of the time and the text model 93.7%.
6. **Breach risk at open time beats priority.** Flagging the same 24.3% of Nov–Dec tickets, the model
   catches 50.8% of breaches; flagging every P1 and P2 catches 35.9% (AUC 0.822 against 0.602).

## Recommendations

1. **Open problem records for the top two causes** (owner: supply chain IT / Oracle applications lead). For
   ship confirm, an automatic retry of failed interface trip stops; for OTM, a resend job for order
   releases stuck in error. Expected impact: the two causes average 74.2 tickets a week; if a fix removes
   half of them (my assumption), that is 37.1 fewer tickets a week. Test: compare weekly tickets for each
   cause for four weeks before and after, with the other causes as the control.
2. **Write the predicted cause and breach risk onto each ticket** (owner: ServiceNow platform team). Route by
   cause when confidence is 45% or more; otherwise leave it for a person. Test: two weeks in shadow mode,
   then an A/B split by ticket number (odd routed by the model, even as today), comparing reassignments and
   breach rate.
3. **Start each morning with the at-risk list, not the oldest ticket** (owner: queue lead). Test: breach
   rate on at-risk tickets for the four weeks after against the four weeks before.

## SQL queries

| Query | Purpose | Rows |
|---|---|---|
| `cause_ranking` | Root causes ranked by tickets per assignment group and overall (GROUPING SETS, RANK), with median hours and breach rate | 65 |
| `top5_share` | The headline: share of tickets from the five biggest causes | 1 |
| `weekly_top5` | Tickets a full week, top 5 against the rest, change on last week (LAG) and running share | 24 |
| `repeat_same_order` | Repeats of the same cause on the same order within 7 days (LAG over order) | 12 |
| `order_flow_funnel` | Orders reaching each step and median hours from the step before, with and without a ticket | 12 |
| `category_vs_cause` | The picklist category against the cause, how often "Other" and the wrong group | 13 |
| `breach_by_priority` | Breach rate by priority, right group against reassigned | 4 |
| `open_queue` | The open queue at the snapshot with cause, risk and SLA hours left (the prototype) | 36 |
| `open_ageing` | Open tickets by age band and how many are past SLA | 4 |
| `model_check` | The two models against their baselines | 15 |

## Walkthrough

1. The page opens on the customer view: the analyst's queue console, grouped by root cause. Tap
   **Open the biggest group**: its tickets appear riskiest first, with "Past SLA" and "At risk" badges.
2. Tap **Link them to one problem record**: the group turns green and the banner says how many tickets this
   cause raised since July and how many were repeats.
3. Choose **Today: by age** to compare: the same queue as a flat list. **Work the oldest ticket**, then
   **Work the next ticket**: the banner shows the same cause turning up again, worked alone.
4. Change **Assignment group** to see one queue at a time.
5. Flip the switch to the **WWT team view**: the cause ranking with a per-queue drill-down, the weekly
   trend, the order-flow waits, the model check and "Check the numbers".

## Tested with

From PLAN.md, all in `tests/test_project.py` (12 tests pass):

1. **A different seed (7):** the top-5 share stays between 55% and 68%, and both models still beat their
   baselines.
2. **A ticket with no cause in its text** ("pls help asap, customer chasing", "Not working since morning"):
   both go to "Needs a person"; a clear ship confirm ticket next to them is routed correctly.
3. **The OTM queue only:** its top cause is an OTM cause, not the overall leader (ship confirm). In the
   prototype, a group with no open tickets shows the empty state instead of a blank list.

## How I used AI

Claude wrote the first drafts of the data generator, the SQL, the two models, the prototype and this README.
I checked by hand: I recomputed the headline share in pandas and compared it with the SQL (a test does this
on every run), read through about 30 generated tickets to see that the text looks like real queue tickets,
and looked at the customer and team views in screenshots at desktop and phone widths. The guide test clicks
through every step at both widths on each check.

One correction: in the first run, the keyword rules got 92.9% right, close to the model's 92.3%. That was
because each synthetic cause used only its own words. Real tickets describe what the requester sees ("portal
still shows not shipped" on a ship confirm failure), so I added overlapping symptom phrases. Keyword rules
then dropped to 80.2%, which is a fairer test of what a text model adds.

## Decisions

- **Synthetic data.** WWT's queue is internal and wwt.com's robots.txt disallows automated access.
- **No logo.** The logo the runner saved was the World Wide Technology Raceway's, not WWT's own, so I deleted
  it and wrote "WWT" in the console bar.
- **Font and colour.** I had no web access to read wwt.com's CSS, so the page keeps the master's Figtree. The
  accent is the blue of the WWT mark.
- **A browser console, not a phone.** The analyst works the queue in ServiceNow on a desktop, so the customer
  view is a ServiceNow-style list in a browser window.
- **Volume.** About 35 tickets a weekday and 120 orders a day, so the Monday snapshot has a real queue (36
  open tickets). The first run at 14 a day left only 15 open.
- **Ground truth.** `true_cause` in `tickets.csv` is the synthetic answer. The models train on 300 labelled
  Jul–Aug tickets and are scored on the rest; the headline uses the model's predicted cause, not the answer.
- **SLA hours** are my assumption: P1 6, P2 16, P3 48, P4 96 calendar hours.
- **"Repeat"** means the same predicted cause on the same order within 7 days.

## Limitations

- Synthetic data: real numbers will differ. The 12 root causes, their shares and resolve times are
  assumptions shaped to the job post, not WWT figures.
- There was no app walk-through: the journey comes from the job post and Glassdoor reviews in RESEARCH.md.
- The text model learns from my generator's phrasing. Real tickets are messier; the 93.7% would drop, and the
  first real step is hand-labelling a few hundred tickets.
- SLA is counted in calendar hours, not business hours, and ignores "awaiting customer" pauses.
- The 37.1 fewer tickets a week rests on an assumed 50% fix rate.

## Reproduce

Needs a Postgres connection string in `.env` as `DATABASE_URL` (a free Neon database works).

```bash
pip install -r requirements.txt
python generate_dataset.py      # writes data/*.csv (fixed seed) and runs model/run.py
python helpers.py               # loads the CSVs into Postgres and runs every query in sql/queries.sql
python -m pytest -q
```

`python report/chart.py` redraws the chart above and prints the numbers quoted here. The Tableau screen is
specified in `tableau/dashboard_spec.md`.
