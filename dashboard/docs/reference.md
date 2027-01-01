# Dashboard reference

Rules that aren't obvious from the code.

## Contract with `/mcp/stats`

The collector calls `GET /mcp/stats?days=N` (1 to 365) with the bearer token. The
call counts against the server's per-address limit of 300 requests a minute.

- `days` is newest first, one record per UTC day. The collector snapshots `days[0]`
  as the day in progress. Counters are cumulative and start over at 00:00 UTC.
- `distributor_quota` is current state, whatever `N` is. `daily_users` is already
  counted per Eastern day.
- Hourly lists are UTC hours (index 0 is 00:00 to 01:00), and `null` means not
  recorded.
- The server keeps 365 days, clears `tool_apps`, `latency` and `popular_terms` on
  days 30 or older, and trims a past day's `tool_apps` to 14 apps plus `other`.

### Adding a field on the server

- In the sections named in `collector.COUNT_MAPS` (`tools`, `upstream` and others),
  values must be numbers from 0 to 10^12 or `null`. A new string, list or nested
  object there fails the whole fetch until the validator allows it.
- Any other number is treated as an additive counter: subtracted and added when days
  are re-cut, and summed over a range. A field that isn't additive needs an
  exception in `eastern.py` (`NOT_COUNTERS`, `_counters`) and `data.js` (`skip`).
- A new hourly list goes in `_hourly`, and the counters it places go in `_sibling`
  and `_family_groups`.
- A new failure reason goes in `eastern.FAILURE_REASONS` and `FAILED` in
  `labels.js`, or it counts as a "found nothing" reason.

### Merging a fetched day

- Fewer calls than the stored record means the server's counts were reset: the
  stored record is kept and a warning added. No warning if the reply is older, as
  with an imported file.
- Otherwise the new record wins, except that a top-level field which is missing,
  `null` or empty keeps its stored value. This preserves what the server cleared.
- A top-level field that has a value is replaced whole. If a server rollback drops a
  nested count, fetching those days again drops it here too.
- An import doesn't prune, but the next poll prunes old imported snapshots.

### Quota and budget days

- The collector puts the stats reply's `distributor_quota` into the saved health
  sample. A failed health fetch keeps the previous sample and its time, so fresh
  counts are never paired with old health.
- Mouser's budget day starts at 06:00 UTC by default, and DigiKey's and the
  per-address allowances at 00:00 UTC. The page reads Mouser's hour from
  `distributor_quota.mouser.resets_at`, else uses 6.
- `ext_sent` is part of `sent`, and `ext_held_back` and `ext_refusals` are parts of
  `held_back` and `refusals`. A day without them stays unsplit, never estimated.

## Eastern days

The server counts per UTC day, and `eastern.py` re-cuts those into midnight to
midnight `America/New_York`.

- A snapshot within 90 seconds of a boundary is exact. Otherwise the value is
  interpolated between the known points around it.
- Each kind of count is placed by its own hourly list: failures by `failed_hours`,
  refusals by `refused_hours`, holds by that distributor's `held_back_hours`, waits
  by `waited_hours`, and the rest by tool calls. Failures and refusals cluster in
  single hours, so spreading them by call volume puts them on the wrong day.
- Where a list is recorded, the window's total equals the sum of its bins, so
  totals agree with the hourly charts.
- Rounding happens once, on the finished window, by largest remainder, so outcomes,
  reasons and refusal groups still add up.
- Distinct counts (`callers`, `parts_asked.*.distinct`) can't be split and are
  `null`. `addresses` is only an upper bound.
- `approx` means something was estimated. `exact_calls` means the hourly calls
  needed no estimate. Both can be true.
- `compare_today` is yesterday from midnight to the same wall-clock time.
- The first day, if it starts before the stored data, is `partial_start` and left
  out of ranges and charts. Today is `partial_end`.

### Saved days

- A day is saved in `eastern_days` once every UTC day it touches has its final
  record. After 45 days its snapshots are gone and the saved row is what's left.
- After changing the arithmetic, raise `eastern.RULES_VERSION`. Rows are recomputed
  only while their inputs exist, and an exact day is never replaced by an estimate.
- Only polls upgrade saved days, at most `BACKLOG_PER_POLL` (24) a time, so no poll
  holds the store's lock for long.

### Which tools failed, by hour

`hour_problems` and `hour_counts` come from differences between consecutive
snapshots. A gap of up to 75 minutes goes to one hour, and up to 12 hours to every
hour it covers. A longer gap, or a count that went down (a restart), gives nothing.

## The "since the deploy" window

- `PROBLEMS_SINCE` wins. Otherwise a new store starts at its first health check, and
  each version change moves the start to the last fetch that saw the old version
  (else the first that saw the new one).
- A snapshot up to 10 minutes after the start, taken before the new version was
  seen, is used as the baseline instead of interpolating.
- Every other number covers the whole range; the window only adds the
  "N since <version>" figures.

## How problems are judged

Rejected arguments, calls turned away by limits, and failures are problems. "Found
nothing" is a normal answer. Lookups held for a blocked address are not problems
anywhere.

"Worth a look" has a row for each service the server calls and one for the server.
A failed call goes to the row of the service its reason blames.

| Notice | Level | Shown when |
| --- | --- | --- |
| Failed calls, by tool and reason | critical | any |
| Turned away by our limits | warning | any |
| Refused by a distributor | warning; Mouser's daily limit is info | any |
| Error answers from a service | warning | see below |
| Datasheet link turned away or failed | warning | any |
| Live stock lookup failed with no fallback | warning | any |
| Live stock lookup answered from the snapshot | info | any |
| Database or JLCPCB slot wait | warning | 10 s or more |

Error answers are noted at 3 or more that are at least 2% of requests, or at 5 or
more server errors, timeouts, dropped connections, challenges or other errors.

- 2xx answers and our own cancellations are fine. A 3xx is an error.
- Mouser's limit replies count as 429 and are left out: they have their own notices.
- A service with its own failure reason is noted only if a failed call blames it.
  Mouser and DigiKey failures aren't counted by path, so when both the API and ext
  had errors, the lost lookups are shared in proportion.

Live state sits above the rows and clears itself: a failed or overdue update (two
polls plus 10 minutes), a failed health check, an unhealthy server, a stale catalog,
waiting database jobs, and counts not kept across restarts. The dashboard's own
warnings, such as a reset server count, sit under the rows for 7 days.

### Dismissals

- They are stored in the dashboard's database, so they hold on every device.
- A notice's key is its kind and subject, such as `failed:<tool>:<reason>`. A
  dismissal records the Eastern day of the data and the count that day.
- The notice returns when the selected range has something newer: more that day, or
  any on a later day.
- Dismissing a row dismisses each notice in it. The newest 500 are kept.

## Users and versions

- `daily_users` are the server's estimates and are never re-cut. Earlier days show
  distinct caller addresses, labelled as the older measure, and the two are never
  mixed.
- Version runs come from the server's listed `starts` (exact to the minute) and the
  dashboard's own health checks (between two checks), so a rollback is its own run.

## Design decisions

- Symptoms come first ("Worth a look", traffic, tools) and saturation after (limits
  and queues).
- Rejected arguments are kept apart from failures. Show which argument, never its
  value.
- Calls, sessions and users are compared like with like: whole days on both sides,
  or today against yesterday to the same time.
- Latency is p50 and p95 from buckets. A mean only appears beside them.
- The tool table adds a percentage only on a base of 30 or more, and greys tools
  with under 30 calls. No gauges or pies.
- Keep colour for what needs action, and never let colour alone carry meaning.
- Mark estimates as estimates ("about", "estimated").
- The data has no session ids, tool sequences, retries after failure, reply sizes,
  tokens or model names. The stats hold no IPs or caller ids by design, and hosted
  apps call from shared addresses, so per-person numbers are only estimates.
