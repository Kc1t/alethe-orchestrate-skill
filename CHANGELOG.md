# Changelog

The version is the integer in `skills/alethe/SKILL.md` under `metadata.version`.
Alethe installs and updates the skill by that number.

## Unreleased

Fixed:

- `gemini-4-argon` used the Batch price ($2/$10); Google's Standard price is $4/$20.
- The playbooks editor keeps every routing preset: `routing.presets` holds Economy, Balanced and
  Performance next to the active one in `basedOn`, `roles` and `rules`, and the editor loads them
  back. Saving writes the preset last edited, not the last one viewed.
- opencode workers wrote into the lead checkout; `PWD` is now the worker's cwd (#21).
- Copilot answers and permission denials were lost (#21).
- `usage --refresh-agy` no longer fails when Windows keeps the temporary folder busy (#16).
- Read-only Claude Haiku workers without MCP run with `dontAsk` and `--tools Read,Grep,Glob` instead
  of plan mode, which promoted them to Sonnet; a CLI without `--tools` refuses them (#17).
- Codex quota on ChatGPT Go: its only window, 30 days (`window_minutes: 43200`), is read as `month`
  and counts as a main window, so `usage`, passive mode, quota guards and the editor treat it as a
  known reading instead of `missing`.
- Codex quota skips newer session files that hold no `rate_limits` (Codex Desktop leaves files with
  only `session_meta`) and reads the newest of the 20 latest rollouts that has a reading.
- The hook accepted no input that started with a UTF-8 BOM, as some Windows shells send it:
  `hook.py` and `orchestrate.py hook` silently printed nothing. Both now strip the BOM.
- A resume whose session the provider could not find no longer passes as success. Agy answers an unknown
  session id by starting a new session with another id and can end `DONE` from the short resume brief alone.
  The runner now compares the returned `sessionId` with the one sent (Claude and Agy keep it on a real resume)
  and fails the worker with `failureKind: session_not_found` and no handoff status. Its spend is still reported.
- `maxReportedCostUsd` and `maxReportedTokens` count only what a resumed worker added. They summed the running
  totals the providers report for the whole conversation, so a resumed worker was charged for the earlier turns
  again. The earlier total is read from the same orchestration folder; when it is not there the reported value is
  kept (never lower) and `resumeIncrement` in `outcome.json` is `unconfirmed`. Other providers are not adjusted.

Changed:

- Read-only workers on Agy, Kimi, OpenCode, Copilot and custom CLIs run in a disposable worktree
  checked with git status (`verifyReadOnly`, `readOnlyViolation`, `touchedFiles`) instead of being
  refused. `provider: auto` routes read-only work only to Codex or Claude (#21).
- Claude write workers may run shell commands except denied ones; Claude is no longer treated as
  confined (#21).
- The missing-`isolate` warning covers every unconfined writer (#21).
- `validate` refuses worktrees in folders outside git (#21).
- Unknown effort names no longer rank as medium; adapter commands match by stem, ignoring case
  (#21).
- Playbook `models` entries accept `efforts`; `adapters` entries are validated (#21).
- `goal max` makes delegation the default: the lead stays direct only for one file, one obvious
  edit or about 5 tool calls, writes one "Alethe: N units -> who does each" line, and delegates
  every other bounded unit. Other goals and `playbooks.yaml` keep their thresholds (#18).
- Project modes inherit the `everywhere` rules (up to the 8-rule limit) in the hook and in
  `mode show`, without copying them into `modes.json`; expired `everywhere` modes still drop out.
- Hook reminders print the interpreter that runs the hook, isolated (`"<sys.executable>" -I`),
  instead of a bare `python3`, which is missing or a Store stub on many Windows installs.

Added:

- `prices.json` lists OpenCode models for `models` and `dry-run` estimates: 89 OpenCode Zen models
  (`opencode/opencode/*`, from the Zen price table; free models at 0) and 23 OpenCode Go models
  (`opencode/opencode-go/*`, from each model vendor's own price page; Go Plus and Go Teams share
  them). Prices are the short-context tier and the list price before limited-time discounts. Go
  models with no published price (Tencent Hy, contributor models) stay unknown.
- `prices.json` covers every built-in provider: Claude Fable, newer Codex models, Gemini 4 and 3.8
  for Agy (with its effort-suffixed names), Kimi K3 for the Kimi CLI and the Copilot model list at
  each vendor's token price. Copilot bills premium requests, so its entries are a yardstick only;
  MAI Code models and `auto` have no published token price.
- OpenCode and Copilot are built-in providers: per-run deny rules (OpenCode through
  `OPENCODE_CONFIG_CONTENT` with `run --standalone`, Copilot through `--deny-tool` and
  `--excluded-tools`), subagents off, resume, denials in `permissionDenials`, OpenCode tokens and
  cost, and Copilot `premiumRequests` (#21).
- Workers can name an adapter from the playbooks file as their provider (`provider: "kiro"`);
  the tier's model and effort go through its `modelFlag` and `effortFlag`. `scaffold --provider`
  accepts adapter ids (#21).
- Adapter fields `promptFlag` (prompt flag placed last) and `denyArgs` (repeated per denied
  command) (#21).
- `decisions` in `validate`/`dry-run` for an effort the provider or model cannot take; `run` refuses
  until the user picks, with a 2-minute default. Plan `effort: null` drops the tier effort (#21).
- Warning when a worker leaves its playbook phase's provider (#21).
- `dry-run` warns when a read-only Claude worker with `mcp: true` uses the `haiku` alias, which Claude
  Code bills as Sonnet in plan mode (#21, #17).
- `checkoutGuard`: source checkouts and submodules are compared around waves with isolated workers
  on unconfined providers (all but Codex) (#21).
- Platform-specific denied shell commands for Claude, Agy, OpenCode, Copilot and adapters;
  `trust.deniedCommands` replaces the list (#21).
- Deny rules for isolated Kimi workers in `.kimi-code/local.toml` (#21).
- Submodules are cloned into worktrees from the local copy (#21).
- `validate`/`dry-run` list uncommitted changes an isolated worker will not see (#21).
- `sharedChanges`: changes in a shared checkout are credited to the workers running at the time
  (#21).
- Guidance for answering `STATUS: NEEDS_CONTEXT` by resuming the worker's session with a short brief instead
  of launching a new worker (`references/briefs.md`), and how providers behave when a session cannot be
  resumed (`references/providers.md`). On a synthetic project the resumed worker's own cost was 12 to 48
  percent below a new worker's with the same quality; the gain is gone for answers of about 20 thousand
  characters or more.
- `report` shows a resumed worker as the increment over the earlier turns of the same session. Claude's
  `total_cost_usd` and Agy's token usage are running totals for the whole conversation, so summing them per
  worker counted the earlier turns again (+82 percent on the measured case). The value as reported stays in
  `costUsdReported` / `tokensReported`; when the earlier total is not in the report the worker is marked
  `incremental: "unconfirmed"` and nothing is estimated. New `totals.resumedIncremental` and
  `totals.resumedUnconfirmed`. `plan.json` now records `resume`.
- `report` labels a list-price estimate next to the reported cost of workers whose CLI reported no cost or
  0 (subscription plans such as opencode-go). `estimatedCostUsd` prices the tokens the CLI did report with
  the `prices.json` rates (`estimatePriceKey`, per-worker `usage`); it is shown as `~$X` and totalled in
  `totals.estimatedCostUsd` / `estimatedBy`, never mixed into `costUsd`. Labels that report only 0 are named
  in `totals.costZeroBy` ("reports 0 (subscription)"). A missing model or rate stays `null`, listed in
  `totals.estimateUnknownFor` ("no price for <worker>"); a resumed Agy worker is never priced twice.
  A model with an effort suffix (`gemini-3.8-flash-high`) falls back to its base model's price when it
  has none of its own. Workers whose CLI reports no tokens (Kimi, Copilot) are named in
  `totals.noTokensFor` ("reports no tokens to estimate from") and resumed Agy workers in
  `totals.estimateWithheldFor`, instead of "no price".
- `report` and `status` also show the lead's own spend during the orchestration as a list-price estimate
  read from the lead's Claude Code transcript, counted over the orchestration's window and never mixed into
  reported worker spend (`leadSpend`, `totals.leadEstimatedCostUsd`,
  `totals.combinedEstimatedCostUsd` = lead + workers). `new` records the Claude Code session behind a claude
  lead; `--session ID` or `--transcript PATH` names one when it was not. No transcript, a non-Claude lead or
  a missing price is said so (`not recorded` / `not read for <provider> leads` / `cost unknown`), never 0.

## 24 (2026-11-04)

Fixed:

- Claude final-result selection ignores trailing system/task-summary and rate-limit events,
  preserving success and error outcomes (#3).
- Agy read-only plan mode keeps slash expansion; denied actions reach `permissionDenials` and
  empty denied responses are permission failures. Reviewers receive a diff file for shell-free
  inspection (#5).
- Custom commands detect unsafe flag/value, equals, short-form and config overrides, including
  after placeholder substitution (#7).
- Unreadable Claude/Codex safety help retries once, is never cached, and refuses worker launch.
  Worker environments filter unrelated secrets; Claude uses only user settings when supported (#8).
- `stop` skips final workers and verifies recorded OS process start times before signalling;
  unverifiable/legacy PIDs are reported without being killed (#11).
- Worktree and seed destinations reject symlink/junction escapes; every internal git call disables
  hooks and fsmonitor and ignores inherited `GIT_CONFIG_*` overrides. Editor trace labels render as text (#11).

Changed:

- Kimi/custom `mode: read-only` is refused: choose Codex, Claude or Agy, or use `mode: write`
  with `isolate: true` for a disposable worktree (#6).
- Worker `cwd` is confined to the invoking checkout (or invoking directory outside git); the user
  can allow additional absolute `trust.cwdRoots` in the saved policy. `taskFile` must resolve
  within the plan directory or orchestration folder; copy external briefs there (#8).
- Plan `allowUnsafe: true` now also requires user-authorized `trust.allowUnsafe: true` in the saved
  policy. A plan cannot grant trust; only explicit user instructions may change it (#7).

Added:

- Validated saved-policy `trust` settings: `allowUnsafe`, `cwdRoots` and `workerEnv`, all off/empty
  by default (#7, #8).
- `clean [--older-than DAYS] [--yes]` previews old completed orchestration folders and temporary
  runs (14 days by default), deleting only on request and retaining all current sessions,
  unfinished waves and open or unverifiable worktrees (#11).

## 23 (2026-11-03)

Added:

- Native Antigravity (`agy`) quota reading and guarding: `usage --refresh-agy` runs
  `agy -p /usage --output-format json` (zero tokens) and caches the `5h`, `week`, `argon`, `3p-5h`
  and `3p-week` windows. `run` and `dry-run` now guard `agy` workers by model family (`5h`/`week`
  for Gemini Flash, plus `argon` for Argon models, or `3p-5h`/`3p-week` for third-party Claude/GPT
  models inside Antigravity) and warn on model-specific low windows even when `5h`/`week` are not
  low.
- Two-stage review pattern (`spec-validator` + `quality-reviewer`) and external state resolution
  (`STATE.md` / `PLAN.md` + `note --kind add` after `STATUS: NEEDS_CONTEXT`) in `playbooks.yaml`
  and `references/briefs.md`.
- The passive quota line shows Antigravity after `usage --refresh-agy` has cached a reading.
  Spare-room suggestions apply to subscription workers in `passive.prefer`, never the lead's
  own Claude or API-billed providers (commit `387dcfd`).

Fixed:

- Validate `modes.json` on read as well as write: bound and sanitize rules, validate goal/care
  and timestamps, and prevent unvalidated rules from reaching hook context (#10).
- Explicit everywhere modes expire 30 days after being set and renew when set again. Legacy
  modes gain a persisted expiry; the built-in passive default remains on after expiry (#10).

Changed:

- Passive autonomy requires subscription billing and fresh quota room; API billing or unknown/
  stale quota needs approval. Unrequested multi-wave or multi-worker orchestrations require a
  dry-run preview and approval before the first wave, with the documented exceptions (#9).
- Keep `quota.whenSpare: spend-strong` as the default, restricted to subscription quota; onboarding
  now asks whether to keep passive, limit it to the project, or turn it off (#9).
- Both READMEs disclose hook frequency, local files read, no network traffic, and how to disable
  the behavior or uninstall the hook (#10).

## 22 (2026-11-03)

Added:

- Default goal `passive`: watch the lead session's spend and local quota, hand cheaper bounded
  units to workers without a playbook, preferring spare Codex subscription quota. `/alethe
  passive` enables it explicitly; project/everywhere off and `ALETHE_PASSIVE=0` control the default.
- `spend` reads Claude Code transcripts with incremental caching, deduplicates responses and
  separates lead/delegated tokens and list-price estimates. Unknown model prices stay unknown.
- Quiet session hooks: a first-prompt brief, then time/spend/quota checks, including JSON context
  on `PostToolUse`. Optional `passive` playbooks settings tune checks and routing preferences.
  `mode show` and `doctor` explain the active mode; workers receive no hook output. The small
  `hook.py` entry point skips tool checks before importing the runner until the cached interval
  expires; prompt checks still detect spend and quota changes immediately.

Fixed:

- Current orchestration pointers are isolated by `CLAUDE_CODE_SESSION_ID` or `ALETHE_SESSION`,
  with no fallback to another session's global pointer; sessions without an id keep `current.json`.
- `spend` prefers the active Claude session transcript before the newest file, and the passive
  brief names the alethe skill and the runner's absolute command path.
- The macOS current-folder test compares resolved paths across `/var` and `/private/var` aliases.

## 21 (2026-10-31)

Added:

- Playbook condition `price-above:<usd>`: holds when the model the unit would run on lists an
  input price above `<usd>` per 1M tokens in the price table `models` shows. A model with no known
  price cannot establish it. A rule such as `if: price-above:5` → `use: { tier: cheap }` steers a
  phase off expensive models.
- Playbook condition `spent-above:<usd>`: holds when the orchestration's reported spend, as
  `status` and `report` total it, is above `<usd>`. Only cost the CLIs reported counts.
- The editor has a `spent` selector in the scenario bar, kept in the link, and simulates
  `price-above` from a `model-prices` block that `editor` fills from the price table.

## 20 (2026-10-31)

Added:

- Goal `freestyle` (`/alethe freestyle`, or `mode on --goal freestyle`): no playbook, plan or
  waves. The lead works as usual, checks quota before heavy steps, and says in one line when a
  cheaper or better route exists, such as handing a mechanical step to a Sonnet worker. It takes
  cheaper routes that keep the quality and says so, and asks before anything that costs more.

Fixed:

- The editor builds a label, a mark and a quota window for any provider named in `providers` or
  `adapters` that it does not know, such as `opencode` in front of NVIDIA models. Before, its
  boxes rendered without a name or icon.

## 19 (2026-10-23)

Added:

- `report --format html` (`/alethe report html`) writes the report as one offline page in the
  orchestration folder and opens it: the totals in one line, a routing map from each wave through
  the lead to the providers it used with each one's share of the tokens, the plan changes, the
  workers, and what is left to do. Without Python the lead fills `assets/report.html` with the
  JSON it counted, and the page works out the totals.
- `new --lead provider:model` records which CLI and model lead the orchestration, the one that
  plans and writes the prompts. Without it, a lead running in Claude Code is detected. `report`,
  `status` and the report page show it, the page at the center of its routing map.

Fixed:

- The editor's YAML reader no longer holds two invisible line-separator characters in its source.

## 18 (2026-10-23)

Added:

- `editor` (`/alethe editor`) writes the playbooks as one offline flow page and opens it: each
  playbook as a flowchart with its conditions, fallbacks and resolved models, profile switches, the
  latest quota readings as the `now` preset, simulated quota, and YAML to copy or download after an
  edit. The page reads the YAML itself, so without Python the lead fills `assets/editor.html` from
  the shell.

## 17 (2026-10-22)

Added:

- `usage` reads real quota without Alethe: Claude's windows from each Claude worker's rate-limit
  event, Codex's from its own session files. Before every wave the lead checks it and, under any
  goal or profile, moves work off a provider that is running out, telling the user in one line
  with the numbers and reset time.
- A quota stop line, `quota.stopAt` (95%, 90% under savings, 98% under aggressive): `run` refuses
  a wave on a provider at or past it and skips queued workers once a wave crosses it, unless the
  user agreed to `--allow-low-quota`. When moving the work would lower the tier it needs, every
  provider is low, or the forecast passes the line, the lead stops and asks with options: wait for
  the reset, another provider, a cheaper tier for some units, only the units that fit, or another
  CLI or account.
- `dry-run` shows `quotaForecast`, what the wave may take of each window, learned from what past
  waves took. `usage --refresh-claude` reads Claude's quota now with a one-line Haiku call.
- `models` and a bundled `prices.json` with official list prices, each with its source and date.
  A model with no price or a price older than 60 days is looked up on the vendor's pricing page,
  never guessed, and saved to `alethe-prices.json` with the provider's billing. `dry-run` shows a
  labeled list-price estimate; the report still shows only what CLIs reported.
- `playbook --pick` and `playbook <id>` print only what the lead needs, instead of the whole
  600-line file.
- `run --detach` and `wait` keep a wave alive past the shell tool's timeout.

Changed:

- The playbooks file is the single source of model tiers: the runner resolves cheap, standard and
  strong from it and the active profile, so `economy` and the savings profile now take effect.
  `policy.modelTiers` still wins when set and `doctor` suggests moving it. `validate` and `dry-run`
  warn when a worker would run on a CLI's default model, and a broken playbooks copy is refused.
- Cache reads are reported apart and no longer count toward token budgets or the Value split.
  Codex usage is summed across turns and Claude's cost per model is kept.
- A short glossary separates playbook, profile, goal and runner strategy.
- One skill instead of two: the skill is now `alethe` in `skills/alethe`, and the separate `/alethe`
  shortcut is gone, so installers no longer ask which of the two to install. The plugin keeps the
  name `alethe-orchestrate`.

Fixed:

- A runner killed by its shell no longer leaves workers running: signals stop the wave, Windows
  workers run in a Job Object, spend is written as it happens, and `status`, `report` and `stop`
  detect an interrupted runner and kill its leftover workers.
- `seedPaths` refuses globs and pathspec magic and copies untracked files inside a tracked folder.
- The prompt hook reads UTF-8, so projects with accented paths keep their reminder.
- Windows file replacement retries while another process holds the file, git calls have
  timeouts, the Claude cost cap is recorded only when it was passed, Agy is no longer killed as
  idle, and `--run-dir` no longer makes a shared folder current.
- Docs matched to the code: `mode: read-only`, the `report` default, every wave status and the
  policy budget fields.

## 16 (2026-10-21)

Added:

- `/alethe` is now a skill of its own, so it comes with `npx skills add` and works in every agent,
  not only in the Claude Code plugin. It replaces the plugin command of the same name.

## 15 (2026-10-21)

Added:

- `mode on --everywhere` keeps orchestration on in every project with no expiry, so the user never
  has to call the skill. `mode off` in a project turns it off there only, and a project mode wins
  over the default. Setup offers it once, with the goal of the active profile.

Changed:

- The skill's description tells agents to use it proactively when a request splits into bounded
  independent units, so it comes into play without a command in agents that have no prompt hook.

## 14 (2026-10-21)

Added:

- Python is optional. Without it, or when the user asks, the lead follows `references/manual.md`:
  it detects the CLIs, offers two to four options, starts the workers from its own shell with the
  same flags the runner uses, and writes `report.md` from what each CLI reported. Limits are
  counted by the lead after each wave instead of enforced, and the preview diagram is Mermaid.

## 13 (2026-10-19)

Added:

- `/alethe` in Claude Code, and short commands after the skill's name elsewhere: `report`,
  `status`, `list`, `stop`, `skip`, `switch`, `freeform`, `budget`, `mark`, `setup` and `help`.
- `new "<title>"` starts an orchestration folder and makes it current, and `run --in current`
  adds the next wave. `report`, `status`, `budget`, `note`, `stop` and `mark` then need no folder,
  and `mark` needs no run.
- `list` shows recent orchestrations with their waves and spend, and `use` makes one current again.
- `stop` ends the running workers of an orchestration and skips the queued ones.
- `note` records a change to the plan. The report lists them under "Changes to the plan" and
  `status` shows the latest.
- `mode on` keeps orchestration on for a project with a goal (`save`, `balanced`, `max`), an
  optional `careful` level and the user's standing rules, until `mode off` or 12 idle hours. The
  Claude Code plugin's prompt hook reminds the agent while it is on, so the user calls the skill
  once.
- The skill joins mid-task and inside other workflows such as spec-driven development, taking the
  work so far as its plan, and runs with the CLIs it finds when nothing is configured yet.

Changed:

- Playbooks are where the lead starts, not a contract. Between waves it can skip, repeat or add a
  phase, do a step itself, switch playbooks or go freeform, and the user can ask for any of these.

## 12 (2026-10-19)

Fixed:

- On Windows, npm installs CLIs as `.cmd` shims, and cmd.exe cut a prompt passed as an argument at
  its first newline. Kimi workers lost everything after the first line of their task, including
  the worker contract, and a quote in a task could run another command. The runner now launches
  the shim's real target directly, and refuses risky arguments for a batch file it cannot read.
- Kimi write workers failed at startup: Kimi refuses `--yolo` with `--prompt`. Kimi's prompt mode
  always approves every tool, so `auto` no longer sends read-only work to Kimi.
- Codex resumed sessions without the worker's sandbox or effort.
- A Claude worker that timed out left no session id to resume; Claude now streams its events.
- A large prompt sent through stdin could block the runner before any deadline applied.
- On macOS and Linux, a child process that ignored the stop signal survived a timeout.
- A writer in a repository with no commits lost its result; it now succeeds with no diff.
- A stray non-JSON line made a worker's whole output unreadable.
- Workers whose CLI prints plain text now get a `result.md` too.
- The saved-policy note said Alethe erased budgets and model tiers, which it no longer does.

Added:

- `budget <folder>` sets limits on calls, reported cost and reported tokens for every wave of an
  orchestration, enforced by each run.
- Plan budgets take `maxReportedTokens`, the limit that covers CLIs that report no cost. Claude
  workers also get their share of the cost limit as `--max-budget-usd`.
- Codex and Claude workers cannot start subagents, and start without MCP servers unless a worker
  sets `mcp: true`. Every worker runs with `ALETHE_ORCHESTRATE_WORKER=1`, and `run` refuses to start
  inside one.
- Workers end with a `STATUS:` and a `SUMMARY:` line, and validators with a `VERDICT:` line. The
  runner reads them, and the report lists blocked, doubtful and failed work with what to do next.
- A read-only tripwire compares the checkout before and after each read-only worker, and a writer
  in the main checkout records which files already had changes.
- Each outcome has a `failureKind`, such as `rate_limited` or `auth_required`, read from the logs,
  plus the tools Claude denied and the models it billed.
- `mark` records whether a result was used, partly used or discarded; the report then splits the
  spend between them.
- `status <folder>` prints where an orchestration stands, for picking it up after compaction.
- `idleTimeoutSeconds` stops a worker that prints nothing for that long; `state.json` shows each
  running worker's output size and idle time.
- `validate` and `dry-run` warn about blind cost limits, unpinned models, briefs too small to
  delegate, Kimi read-only work, MCP mentions and writers in a checkout with uncommitted changes.
- `doctor` says whether each CLI is logged in.
- `references/briefs.md` covers writing a brief, reviews, adversarial reviews, validator verdicts
  and panels. Playbooks gain a `risky` condition, and review-gate asks for a verdict.
- The repository is also a Codex plugin marketplace.

## 11 (2026-10-18)

First version published from its own repository. Earlier versions shipped inside Alethe.

- `report` explains what an orchestration did and why: each worker's role, where it ran, how long
  it took, the tokens and cost its CLI reported, what it changed, and what is left to review. It
  reads one run or a folder with one run per wave, as Markdown or JSON, and never estimates a
  number a CLI did not report.
- Plans take optional `title`, `why`, `playbook` and `phase` notes, plus a `why` per worker, for
  the report. They never reach the workers.
- Every run saves its resolved plan as `plan.json`, without the task text.
- Worktrees under `.alethe/worktrees/` are added to the local `.git/info/exclude`, so they no
  longer show in `git status` or get staged by `git add -A`.
- Runs in folders with custom names get their own run id, so two orchestrations that reuse a wave
  name no longer collide on worktree paths.
- Output with non-ASCII text no longer fails when it goes through a pipe on Windows.
- `--version` and `doctor` show the skill version.

## 8 to 10 (inside Alethe)

- Setup takes inventory of the CLIs, models and routes you have, proposes base, savings and
  aggressive profiles, and saves them only after you approve.
- Strategy playbooks with conditions, spare-quota rules, `dry-run --write` and an SVG
  architecture preview.
- Flags that approve every tool in a custom CLI, such as `--trust-all-tools`, `--allow-all-tools`
  and `--yolo`, need `allowUnsafe`.
