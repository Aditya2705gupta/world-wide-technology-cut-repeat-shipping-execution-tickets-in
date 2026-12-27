# Tableau dashboard spec: shipping-execution root causes

Aditya publishes this on Tableau Public from the extracts in `data/`. It is the same screen as the team view of
the prototype. Until it is published, the README shows `report/cause_ranking.png`.

## Data source

- `data/tickets.csv` (one row per incident) joined to `data/ticket_scores.csv` on `ticket_id` (inner join), then
  to `data/causes.csv` on `root_cause` (left join).
- Calculated fields:
  - `Hours to resolve` = `DATEDIFF('minute', [opened_at], [resolved_at]) / 60`
  - `Is open` = `ISNULL([resolved_at])`
  - `At risk` = `[Is open] AND [breach_risk] >= 0.5`
  - `Top 5 cause` = `{FIXED [root_cause]: COUNT([ticket_id])}` ranked with `RANK_UNIQUE` ≤ 5, excluding `needs_person`
  - `Week` = `DATETRUNC('week', [opened_at])`

## Sheets

1. **Headline (BAN):** `SUM(IF [Top 5 cause] THEN 1 END) / COUNT([ticket_id])`, format as a percentage. Shows 61.5%.
2. **Cause ranking:** horizontal bar. Rows `cause_name` sorted by count descending, columns `CNT(ticket_id)`.
   Colour `Top 5 cause` (accent blue / grey). Labels: count and `AVG([breached])` as "breached %".
3. **Ageing and breach:** table. Rows `cause_name`; columns `MEDIAN([Hours to resolve])`, `AVG([breached])`,
   `AVG([breach_risk])`.
4. **Weekly trend:** stacked bars. Columns `Week` (exclude the partial weeks before 6 Jul and from 21 Dec), rows
   `CNT(ticket_id)`, colour `Top 5 cause`.
5. **Open queue at risk:** table filtered to `Is open`. Rows `ticket_id`, `short_description`, `priority`;
   colour by `At risk`; sorted by `breach_risk` descending.

## Dashboard layout (1200 × 800)

- Top: the headline BAN on the left, the `assignment_group` filter on the right (single value, "All" included).
- Middle: cause ranking (left, 60%) and ageing and breach table (right, 40%).
- Bottom: weekly trend (left) and open queue at risk (right).
- One accent colour (#1f5fae) for the top 5 causes; everything else grey.

## Click steps

1. Connect → Text file → `data/tickets.csv`. Add `ticket_scores.csv` and `causes.csv` with the joins above.
2. Create the five calculated fields.
3. Build the five sheets as listed. Apply the `assignment_group` filter to all sheets (Apply to worksheets →
   All using this data source). This is the drill-down per queue.
4. Dashboard → drag sheets into the layout. Add the cause ranking as a filter action: clicking a cause filters
   the open queue sheet.
5. Publish to Tableau Public as "WWT shipping-execution root causes (synthetic)".

## Published link

Not yet published.
