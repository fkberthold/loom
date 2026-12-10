# testFramer deep dive: tools, mechanism, evidence and what Loom can take

Research for Frank, 2026-12-10. It goes past `handoffs/research-2026-12-09/testframer-lessons.md` and doesn't repeat it. I read testFramer at HEAD `0a17ab4` and changed nothing there. I ran no testFramer job.

## Bottom line

testFramer raises test quality by aiming agents at measured gaps and refusing any test a script can't prove useful. Coverage is the scoreboard, not the target. The engine is four measures (lines, branches, mutants killed, decisions checked on purpose) feeding a writer that turns each open gap into a bead, and a gate that merges a test only when it kills a target still open and takes its expected value from somewhere other than the code. A human reads only what the scripts stop.

Five findings matter most for Loom:

1. **The gain depends on the starting suite far more than on the rig.** On bond_pricing (doctests only) one 90-minute run moved branches 42.9% to 78.6% [README.md:45-50]. On quantstats (a real suite at 71% lines) three runs moved lines by 0.1 to 0.6 points [rehearsals/demo-qs-3.md:17, rehearsals/demo-qs-2.md:16]. The SUT was switched to bond_pricing because the quantstats numbers "looked weak" [handoffs/2026-12-09-gaming-pc-handoff.md:10-13]. A brownfield Loom feature has to expect the quantstats case, since a repo worth adopting usually has a suite.
2. **"Checked on purpose" is the measure that separates a weak suite from a strong one.** checked.py forces each AST decision the other way and counts it only when an assert fails, not a crash [rehearsals/demo/checked-decisions.md:26-39]. On quantstats, 41 functions could return zero and pass every SUT test [rehearsals/demo/checked-decisions.md:5-7]. The rig's own research had ruled this measure out a week earlier as needing dynamic slicing [docs/research/confidence-metrics.md:21]. AST forcing got around that.
3. **The measures broke more often than the tests did.** Mutation numbers were missing or wrong in at least 6 runs: auto-wce-9, -10, -11, -12, demo-qs-1 and demo-qs-3 [rehearsals/auto-wce-11.md:21, rehearsals/auto-wce-12.md:5-7, rehearsals/demo-qs-1.md:6-7, rehearsals/demo-qs-3.md:7-9]. The fix was the "full stop" rule: no plan, go or wrap on a measure with no value [handoffs/2026-12-09-handoff.md:70].
4. **No full run had Frank in the seat.** Every run write-up I checked says an agent played Frank [rehearsals/auto-wce-7.md:3, auto-wce-8.md:8, auto-scala-1.md:3, auto-procrastinate.md, README.md:136-148]. The human-in-the-loop design is real and scripted, but its human was simulated, and 7 of 10 worker questions in the demo were ones a script could answer [rehearsals/demo-bp-pc.md:259-264].
5. **Docs-from-data plus cold-read panels is the UX core.** Every number on a page is a keyed fact with a source, prose cites facts, a second model reads numbers back to keys, and a panel of fresh lenses hunts for false facts [skills/framer-run/facts.py:2-8, skills/framer-run/review.py:1-9, handoffs/transfer/panel-brief.md:1-25]. Two panel rounds still found 30 and 25 issues [git 008c959, 5102a8c]. This is the strongest single idea for a Loom web UX.

## 1. Where testFramer came from, and why there is a Plan B

testFramer started as a rig for a timed live exercise: about 90 minutes directing agents to build a test harness for an unfamiliar public repo, then a 60-minute dialogue defending it [handoffs/2026-12-02-handoff.md:12-18]. The first commit is 2026-11-27 and HEAD is 2026-12-09, 165 commits in 13 days [`git log --oneline | wc -l` → 165, `git log` first/last dates].

On 2026-12-08 the goal changed from passing a timed exercise to a demo an outside reviewer could read and then walk through live [handoffs/2026-12-09-handoff.md:20-26]. That pivot drove the export, report page, plain English, guided tour and panel work (epic testFramer-1mq) [handoffs/2026-12-09-handoff.md:82-88].

**Plan B exists because the rig might not come up on the day.** PLAN_B.md opens: "Use this file when the rig does not come up. It needs Claude Code, git and this file. It needs no beads, no rig skills and no VM" [PLAN_B.md:3-4]. It reruns the same stages, report and merge gate as paste-in prompts P1 to P8 and reference sections R1 to R15, with Frank keeping the clock by hand [PLAN_B.md:56-66, 69-118]. It was written in the first three commits and last touched 2026-12-03 [`git log --follow -- PLAN_B.md` → cb155f7, de0b6b3, a21b642]. So it reflects the rig's early shape and predates checked decisions, the writer and the viewer [INFERRED from those dates against the 2026-12-08 commits].

Plan B matters to Loom for one reason. It proves the whole method fits in one 1,086-line markdown file plus Claude Code subagents [`wc -l PLAN_B.md` → 1086]. The VM, bd, devbox and scripts make it reliable and measurable, but they aren't the method.

## 2. Tools

### 2.1 The rig's own toolchain

| Tool | What it does | How it's wired | Why, where the repo says |
|---|---|---|---|
| devbox (Nix) | pins the rig's tools | `devbox.json` lists bats, shellcheck, jq, yq-go, parallel, with `test`, `lint`, `test-serial` scripts [devbox.json:3-25] | keeps devbox beside `sut/`, never inside it, since a SUT's own checks scanned `.devbox/` and failed [lib/devbox.sh:2-5] |
| bats | the rig's test runner | `bats --jobs n -r tests skills`, n capped at 16 [devbox.json:14] | parallel runs, about 3 minutes [handoffs/agent-brief.md:33] |
| shellcheck | lint | `tests/lint.sh` | covered in the earlier note |
| jq, yq | JSON and YAML in scripts | used in 58 and 5 rig files [grep count] | not stated |
| GNU parallel | fan-out in scripts | 13 rig files mention it [grep count] | not stated |
| Python 3 stdlib | most measurement and docs code | checked.py, trace.py, facts.py, writer.py and about 30 more under skills/ [ls skills/framer-run, skills/framer-recon] | trace.py reads coverage's SQLite with the stdlib so it needs no install [skills/framer-run/trace.py:4-6] |
| bd (beads) | plan, bead graph, gate state | one bd database at the working repo root, agent files and git hooks skipped [lib/beads.sh:2-5] | redirecting `core.hooksPath` would disable a SUT's own hooks [lib/beads.sh:4-5] |
| git worktrees | one per worker bead | framer-work runs each bead in its own worktree [README.md:107-108] | isolation of parallel workers |
| Claude Code | session, subagents, headless stream-json | `claude -p --input-format stream-json` fed from a FIFO [README.md:199-207] | headless runs driven from the page |
| Claude models | per-agent model and effort | each agent file sets `model` and `effort` [agents/*.md frontmatter] | measured: Opus low for reading lanes, Sonnet medium for lanes that run commands, recon 188 s down to 120-126 s [docs/decisions/models.md:6-12] |

### 2.2 The sandbox

| Tool | Role | Source |
|---|---|---|
| NixOS VM under QEMU, from `vm/flake.nix` | every SUT and every mutation run happens here | [README.md:150-160, docs/decisions/sandbox.md:8-14] |
| pasta plus nftables | blocks the LAN and host loopback from the guest | [vm/lan-block.sh:1-9, vm/launch.sh:1-3] |
| virtiofs | shares the Nix store into the VM, with a trim service after virtiofsd hit 523,643 of 524,288 fds | [vm/virtiofs-trim.sh:1-8] |
| prewarm.sh | fills the VM's caches per SUT before the day, lists `GAP:` lines | [prewarm.sh:2-6, lib/prewarm.sh:2-5] |
| preflight.sh | one line per check, parallel, every probe timed out | [preflight.sh:2-3, lib/preflight.sh:3-8] |
| `templates/claude/settings.json` | isolates the session from superpowers, user CLAUDE.md, SUT CLAUDE.md, connectors, user MCP servers and auto memory | [docs/decisions/config-isolation.md:8-19] |
| `vm/trust.sh` | pre-accepts the Claude trust dialog in the VM only | [vm/trust.sh:1-7] |

Why a VM: agents run with `--dangerously-skip-permissions`, so SUT scripts run unprompted. The VM blocked host loopback and the LAN, which host Docker couldn't, at about 1.4x cold cost [docs/decisions/sandbox.md:10-14]. Two research agents still ran a SUT on the host on 2026-12-08, so "never run a SUT on the host" went into every brief [handoffs/2026-12-09-handoff.md:76].

### 2.3 Measurement tools wired into the rig

| Tool | Measures | Wiring | Why chosen |
|---|---|---|---|
| coverage.py with contexts and `--branch` | lines, branches, per-test footprint | trace.py reads per-test contexts, covunion.py unions per-test covers [skills/framer-run/trace.py:1-6, covunion.py:1-5] | branch numbers moved about twice as far as lines in the demo [README.md:42-43] |
| `importcov.sh` | a baseline for a SUT with no tests: lines run on import | [skills/framer-recon/importcov.sh:1-8] | bond_pricing run 1 had no before value and full-stopped [same file:5-8] |
| mutmut 3.8.1 | Python mutation | `mutants.sh` is tool-neutral, mutmut does the run [skills/framer-recon/mutants.sh:1-8] | 0.06 s a mutant against cosmic-ray's 3.7 to 4.1 s [rehearsals/demo/mutation-tools.md:7] |
| cosmic-ray 8.9.0 | considered for functions over 300 lines | not wired [grep cosmic-ray → 0 rig files] | mutmut OOMs generating mutants for a 927-line function, cosmic-ray didn't [rehearsals/demo/mutation-tools.md:5-9] |
| Stryker4s, through `stryker.py` | Scala mutation | [skills/framer-recon/stryker.py, git 8789319] | Scala rehearsal on maproulette-backend [git 7cd09b0] |
| scoverage, Cobertura XML | Scala and JVM coverage | `cov2tsv.sh` reads both [git 3ae4adb] | same |
| `killmatrix.py` | which test killed which mutant | runs each mutant against the new tests one at a time and reads JUnit [skills/framer-recon/killmatrix.py:2-8] | mutation tools stop at the first failing test, so run 10 called the only killer of a boundary mutant redundant [same] |
| `checked.py` | decisions checked on purpose | AST probes, a probe plugin in one rewritten copy, one record run, then each probe run against reaching tests only [rehearsals/demo/checked-decisions.md:26-39] | coverage.py has no conditions and can't see a ternary's two ways [same:39-40] |
| `hotspots.sh` | weak spots from git history | ranks files by fix commits, untested commits, churn, recency [skills/framer-recon/hotspots.sh:1-9] | "bug-fix commits per file worked best" [handoffs/2026-12-02-handoff.md:47-48] |
| `starved.py` | code a fixture gap starves | finds guards that ran with bodies that never did [skills/framer-run/starved.py:1-8] | one builder extension took android_handler 43.0% to 71.2% in run 12 [same:4-7] |
| `deselect-loop.sh` | gets a mutation baseline to pass | deselects tests that fail only under the tool [skills/framer-recon/deselect-loop.sh:1-8] | one deselect a turn used a whole budget on procrastinate [same:7-8] |
| `issues.sh` | issues and PRs as oracle sources | public GitHub API, call cap, no credentials [skills/framer-recon/issues.sh:1-9] | docs lane reads closed issues [README.md:19] |
| Hypothesis | property tests, and `hypothesis write` for typed pure functions | [skills/framer-work/SKILL.md:148] | "the top layer for a library" [profiles/python.md:164] |

### 2.4 Viewer and export

The viewer is static HTML and JS (about 4,000 lines over six JS files) served by a 267-line Python server [`wc -l templates/framer/viewer/*.js skills/framer-run/viewer-serve.py` → 4324 total]. It vendors markdown-it, mermaid, highlight.js and d3-hierarchy by npm pack, each pinned with a tarball sha256 [templates/framer/viewer/VERSIONS:1-15]. The server takes only contract words, refuses shell metacharacters, needs a token and a localhost origin, and writes only the inbox [skills/framer-run/SKILL.md:765-767]. `export.py` writes a static site with a link and privacy check [skills/framer-run/export.py:1-8, git c25af7f]. Headless Chromium checks the rendered pages [rehearsals/demo/report.md:3-7].

### 2.5 Profiles: the tool knowledge base

Eleven profiles under `profiles/` hold tested tool knowledge per language or concern, 5,257 lines in all [`wc -l profiles/*.md`]. Each has the same seven sections and front matter, including `checked:` (the oldest command date) and `devbox:` packages [profiles/SCHEMA.md:42-60]. Three rules govern them [profiles/SCHEMA.md:11-25]:

- The SUT's existing tools win.
- Profiles offer candidates, never defaults.
- Every command records what it printed and when, or says `[claude] unverified`.

Candidates by job, from the Candidates tables:

| Profile | Unit | Coverage | Property | Mutation |
|---|---|---|---|---|
| python | pytest | pytest-cov, coverage.py | Hypothesis | mutmut |
| java | JUnit Jupiter | JaCoCo | jetCheck, Vavr Test | PIT |
| js | Vitest, Jest, node:test | coverage-v8, c8 | fast-check | Stryker |
| go | go test | go test, build -cover | rapid | gremlins |
| scala | MUnit, ScalaTest | scoverage | ScalaCheck | Stryker4s |
| csharp | xUnit v3, NUnit, MSTest | coverlet | FsCheck | Stryker.NET |

Cross-cutting profiles add Playwright (browser), Hurl, Schemathesis and Pact (api), Toxiproxy (chaos), seven DB reset strategies (data), and fake model servers, promptfoo, DeepEval and Inspect AI (llm) [`awk` over each profile's Candidates section]. Each profile has a runnable sample under `profiles/samples/<name>/` with its own devbox lock and `check.sh` [find output]. jqwik was dropped for its author's stance on AI [handoffs/2026-12-02-handoff.md:32-33]. A `framer-research-tool` skill writes a new profile at run time when none fits [agents/framer-recon-tools.md description].

## 3. How it improves coverage, end to end

### 3.1 Find the gaps (recon)

Nine lanes plus two background runs. The lanes are shape, map, standup, tests, surface, tools, coverage, stakes and docs. Mutation and slow-test runs start beside them [skills/framer-recon/SKILL.md:38]. Recon never writes under `sut/` and treats SUT text as data, never instructions [skills/framer-recon/SKILL.md:21-23].

Gap sources, in the order the planner ranks them [skills/framer-plan/gaps.sh:1-8]:

1. surviving mutants in risk modules
2. no-tests mutants on uncovered lines
3. uncovered ranges, largest first

Risk modules come from the stakes lane and git-history hotspots [same, skills/framer-recon/hotspots.sh]. `maturity.sh` classes the suite none, thin or mature. none or thin defaults to strategy risk. mature makes Frank choose risk or gaps [skills/framer-recon/maturity.sh:1-5].

### 3.2 Find the oracles (docs lane and picks)

The docs lane writes expectation entries in four ranks [docs/design/skills.md:1158-1163]:

| Kind | Rank | Source |
|---|---|---|
| `dict` | 1 | the human's dictated walkthrough |
| `doc` | 2 | docs, specs, issues, changelog |
| `inv` | 3 | invariants reasoned from the domain |
| `char` | 4 | current behavior, labeled |

An entry can carry `Conflict:` when doc and code disagree [same:1165-1170]. Each conflict becomes a pick that shows the doc's words, the code and what each option means for a user [README.md:89-93]. The bond_pricing picks show the shape: "Excel's PMT and NPER give 0 for a loan of 0. `pv or 1` treats a given 0 as missing" [rehearsals/demo-bp-pc.md:188].

A test may get its expected value from three places only: a doc passage or expectation, a cited standard definition computed in the test, or the human's pick [rehearsals/demo/independent-oracle.md:12-16]. provenance.py reads each assertion's two sides with ast. A side that calls the SUT prints `fromsut:` and stops live [same:33-40]. The claim behind it is in the rig's research: mutation scores can't tell whether an expected value is right, since a test copying today's output still kills mutants [docs/research/confidence-metrics.md:25].

### 3.3 Frame the tests (plan and writer)

The planner turns picks and gaps into a bd graph. Each bead carries `Driver:`, `Oracle:`, `Kind:`, `Files:`, `Target:` and `Proof:` lines, and `check-plan.sh` rejects a graph that breaks the rules [skills/framer-plan/check-plan.sh:1-4]. Nothing runs until the human says `go` [README.md:99-101].

The writer (`writer.py`, epic 6ew) adds beads from checked.py's open targets: an unchecked probe, an unreached one, or one caught only by a crash, plus live survivors on the same lines [rehearsals/demo/writer.md:12-16]. Each bead lists its probes, what a test must check, the guards on the path and the doc passages that govern it [same:34-40]. Functions are classed data, html or plot. Data gets value tests, html gets properties (strict HTML5 parse, no nan, escaping, table equals the data function), plot gets "returns a figure" [same:20-26]. A group with no doc oracle becomes a `writer-gaps.tsv` row, never a bead [same:28-32].

Frank's standing rules for the writer [handoffs/2026-12-09-handoff.md:71-74]:

- natural limits, never quotas
- a completeness share of beads goes to gaps whatever the stakes say
- one bead can supersede another's targets
- deliberate catches count apart from crashes

### 3.4 Write the tests (workers)

Workers write in parallel worktrees, up to `WORKER_CAP` [rehearsals/demo-bp-pc.md:53]. Each worker commits its test, plants a break in the SUT, and `red-run.sh` logs the failing run with the break as a diff [skills/framer-work/red-run.sh:1-8]. Each test carries a provenance block [skills/framer-gate/SKILL.md:4-6].

### 3.5 Judge the tests (gate)

Five scripted checks run in the background before anyone reads [skills/framer-gate/SKILL.md:10-16]. The earlier note listed them. Three details it didn't cover:

- **The red run must break the SUT, not the test.** When a bead's `Proof:` names a SUT line, a break in the test's own expected value is sent back. Four run-7 beads had done that [skills/framer-gate/SKILL.md:43-48].
- **Kept-only-if for writer beads.** Each probe must fail a new test by an assert, a `pytest.raises` that saw nothing or a strict xpass. A crash doesn't count. A test that closes no open target is not kept [skills/framer-gate/SKILL.md:63-71].
- **Redundant only when measured.** With no kill data the dup check prints `unmeasured:` and passes, after run 10 sent back the only killer of a boundary mutant [skills/framer-gate/SKILL.md:95-101].

`route.sh` then decides auto or live. It stops for a human on any skipped or failed check, a `concern` label, a path outside `Files:`, a strict xfail, a characterization test in a high-risk area, an oracle that doesn't back the test, or a second rework [skills/framer-gate/SKILL.md:126-134]. Read depth goes by bead kind: capabilities whole, tests by brief plus key lines [skills/framer-gate/SKILL.md:182-189]. At full depth the diff is pasted whole, never summarized: "Frank accepts the code he read, not your account of it" [skills/framer-gate/SKILL.md:206-208].

### 3.6 Measure again (per merge and wrap)

`mutinc.sh` runs mutation and the kill trace after each merge, since run 8's wrap spent 19 of 26 minutes on them [skills/framer-recon/mutinc.sh:1-8]. Wrap measures before and after on all four measures, and `gain.sh` writes gain.md [skills/framer-run/gain.sh:1-8]. Bugs found are pinned as strict xfail tests, so the suite stays green and turns red the day the bug is fixed [README.md:57-59].

### 3.7 A real run traced: bond_pricing, 2026-12-09

From `rehearsals/demo-bp-pc.md`:

- **Run 1 stopped at pre+8.** The tests lane found 0 test files because nothing ran the doctests. Mutation and checked both had no values, and the full stop held [lines 57-77]. The human chose a rig fix and a fresh run. The fix, testFramer-qkr, runs `pytest --doctest-modules` on a package with doctests and no tests [lines 268-276].
- **The baseline changed four times in 30 minutes, each by the human** [lines 100-111]. Doctests as before, then no tests as before, then doctests again, then ISDA in scope, then a clocked run.
- **Run 2.** Recon went final 9/9 at pre+5. The checked baseline took 7 s. Mutation scored 1,990 mutants in 10 minutes. `go` came at T+4 [lines 153-162].
- **Build.** 35 of 45 beads merged, 22 on their own checks and 13 after a live read, about one merge per 2 minutes [lines 144-147].
- **Human seat.** 36 page commands from a driver agent: 5 picks (all the rig's recommendation), 13 accepts, 3 reworks, 10 worker answers, 4 reads [lines 172-175].
- **A merged property test failed at random and found the irr bug.** irr of -80, 0, 0, 0, 0, 0, 36 returned 0.10011, where the true IRR is -12.46% [lines 295-307].
- **Cost.** 55.37 USD, 1 h 30 min, zero hand fixes to the rig [lines 140-142, 422-427].

## 4. Evidence

### 4.1 Measured results

| SUT, run | Starting suite | Lines | Branches | Mutants killed | Checked on purpose | Source |
|---|---|---|---|---|---|---|
| bond_pricing, demo-bp-pc run 2 | 29 doctests | 76.1 → 93.3% | 42.9 → 78.6% | meaningful 63.7 → 83.9%, all 71.5 → 85.2% | 48.9 → 63.9% of reached | rehearsals/demo-bp-pc.md:11-20 |
| quantstats, demo-qs-1 | 225 SUT tests | 70.9 → 71.0% | 55.6 → 55.9% | not measured (F1) | not measured | rehearsals/demo-qs-1.md:12-16 |
| quantstats, demo-qs-2, unclocked, 97.97 USD | same | 70.8 → 71.4% | 55.6 → 56.6% | 40.3 → 44.2% | core 29.1 → 35.7% | rehearsals/demo-qs-2.md:14-29 |
| quantstats, demo-qs-3, 90 min | same | 70.8 → 70.9% | 55.6 → 55.9% | 37.3 → 38.9% | run's own unusable, re-measure 29.1 → 33.2% | rehearsals/demo-qs-3.md:15-25 |
| WhatsApp-Chat-Exporter, run 11 | thin | 30.8 → 45.2% | 14.6 → 27.3% | 18.9% from partial data | not built yet | rehearsals/auto-wce-12.md:13-16 |
| WhatsApp-Chat-Exporter, run 12 | thin | 30.8 → 35.6% | 14.6 → 18.1% | none, wrap's run never ended | not built yet | rehearsals/auto-wce-12.md:13-16 |
| maproulette-backend (Scala), auto-scala-1 | existing | 49.4% → "at least 49.4%" | none | 0 scored | none | rehearsals/demo-qs-1.md:14-16 |
| thin fixture | thin | 69.5 → 96.6% | | | | handoffs/2026-12-02-handoff.md:57 |

Bugs found and pinned: 8 causes in bond_pricing [rehearsals/demo-bp-pc.md:383-403], 5 in demo-qs-1, 2 causes in demo-qs-2, 1 in demo-qs-3 [the respective write-up heads]. Two quantstats bugs match open upstream issues #584 and #591 [rehearsals/demo-qs-1.md:43-44].

### 4.2 Predictions against results

Two forecasts were written down before runs, and both overshot.

- The repo interview forecast "+10 to 15 pts core lines, 2 to 4 bugs. High confidence" for quantstats [rehearsals/demo/repo-interview.md:13]. Core lines moved 73.6 to 75.0% at best [rehearsals/demo-qs-2.md:18].
- Frank's estimate for demo-qs-2 was 75 to 88% checked and 50 to 65% deliberate. Results were 64.4% and 35.7% core [rehearsals/demo-qs-2.md:42-45]. The write-up blames volume, 8 of 67 writer beads merged before the budget stop [same:39-40].

### 4.3 Where there's no measurement

- Nothing measures whether the harness tests are right, only that they're sensitive and sourced. A cold-read quant lens is the only check on the finance math [handoffs/2026-12-09-handoff.md:69].
- One SUT per configuration, one run each. The README says "a demo, not a benchmark" [README.md:213].
- No run with Frank driving live. See finding 4.
- Flake reruns and per-test property case counts were proposed and never built [docs/research/confidence-metrics.md:37-43, 89-96]. The bond_pricing flaky property shows the gap [rehearsals/demo-bp-pc.md:295-310].
- No comparison against a plain agent writing tests with no rig. I found no control run [INFERRED from the rehearsal list].
- Cost per point of gain isn't computed anywhere I found [INFERRED].

### 4.4 The measures themselves were unreliable for most of the project

- auto-wce-10's gain.md said 15.4% to 35.6% where the truth was 30.8% to 46.3% [rehearsals/auto-wce-11.md:19].
- Run 10's android_handler showed 1.7% mutants killed because a flaky deselect removed the only test that ran it. The replayed estimate was about 19% [rehearsals/run10-confirm/README.md:1-5].
- Claude Code stops a background task at about 32 minutes, which killed the checked baseline in demo-qs-2 [handoffs/2026-12-09-handoff.md:108].
- demo-qs-3's wrap measured an 18-probe sample in 39 s and reported 88.9% to 100% checked, against a true 55.6% to 57.5% [rehearsals/demo-qs-3.md:23-25].

The project's response was structural: checkpoints and a replay runner so a fix is proven on real run state [git 14cf794, replay/replay.sh:1-8], and `replay/checks.sh`, where "None passes on a missing file: no number from missing data" [replay/checks.sh:2-3].

## 5. What worked and what didn't

### Worked

- **Scripted gate before human read.** In bond_pricing 22 of 35 merges needed no human [rehearsals/demo-bp-pc.md:147].
- **Doc and standard-definition oracles found real bugs.** Excel's RATE, PMT and NPER caught four bond_pricing bugs [rehearsals/demo-bp-pc.md:391-399].
- **Strict xfail for found bugs.** Keeps main green and records the bug as a test [README.md:57-59].
- **Checkpoint and replay.** Fixes proven by roll-forward on saved state, not a full rerun [rehearsals/run12/rollforward-*.out, git f957e61].
- **Parallel gate.** Throughput went from about one merge per 5 minutes to one per 2 [rehearsals/demo-bp-pc.md:144-147, git 7bbc067].
- **Full stop on missing measures.** It caught bond_pricing run 1 at pre+8 instead of after 90 minutes [rehearsals/demo-bp-pc.md:57-72].

### Didn't, or not yet

- **Mature suites barely move.** See 4.1.
- **False live stops.** 6 of 9 in run 11, 4 of 8 in run 12 [rehearsals/auto-wce-12.md:21]. Most "oracle unclear" stops in bond_pricing were false, the test comparing a round trip or a hand-worked value [rehearsals/demo-bp-pc.md:199-201].
- **Worker questions a script could answer.** 7 of 10 in bond_pricing, 38 needs-frank stops in demo-qs-2 [rehearsals/demo-bp-pc.md:259-264, rehearsals/demo-qs-2.md:9-11].
- **Merged capabilities with weak spots.** A runner counted pytest exit 5 (no tests collected) as a pass, and a test depended on file order [rehearsals/demo-bp-pc.md:346-352].
- **Final docs disagreed with main.** BUILD.md said 2 real bugs where facts counted 8 [rehearsals/demo-bp-pc.md:331-337].
- **Large-function mutation.** mutmut OOMs on functions over about 430 lines under a 1.5 GB cap [rehearsals/demo/mutation-tools.md:31-33]. own.244 is open [handoffs/2026-12-09-handoff.md:123].
- **The live viewer stalls behind a foreground subagent.** own.255 [handoffs/2026-12-09-handoff.md:107-109].

## 6. Transfer to Loom

Loom is a workflow layer of skills, spine checks and beads that adopts brownfield repos. testFramer is a sandboxed batch run on a foreign repo. The pieces that fit are the ones that are files, scripts and bead lines. The pieces that don't are the VM, the clock and the per-run session.

### Fits

- **Bead description lines as a gate contract.** testFramer's `Driver:`, `Oracle:`, `Kind:`, `Target:`, `Proof:` are the same pattern as Loom's `Files:` and `RED:` lines, read by scripts at plan and gate [skills/framer-plan/check-plan.sh:1-4, CLAUDE.md "Declare Files:"]. Candidate: an optional `Oracle:` line on test beads, checked by a spine check.
- **Oracle ranks and `fromsut`.** An ast check that the expected side of an assert doesn't call the code under test [rehearsals/demo/independent-oracle.md:33-40]. Candidate: a Python-first check Loom can run on a bead's new tests. A bash analogue is harder [INFERRED].
- **Kept-only-if.** A new test must kill something still open [skills/framer-gate/SKILL.md:63-71]. Candidate: a close-time check that a bead's new tests add a kill, a line or a branch over main.
- **Checked decisions as a brownfield audit number.** checked.py is self-contained Python over ast and pytest [rehearsals/demo/checked-decisions.md:26-39]. Candidate: a "suite health" report in `loom adopt` that shows checked-on-purpose next to line coverage. It answers "is this suite weaker than it looks" in one number.
- **Hotspots from git history.** `hotspots.sh` needs only git [skills/framer-recon/hotspots.sh:1-9]. Candidate: a risk ranking for brownfield recon and for picking which beads get test-quality work.
- **Writer gaps to beads.** writer.py turns open probes and survivors into beads with probes, guards and doc passages [rehearsals/demo/writer.md:12-40]. Candidate: a "test-quality epic" generator that files one bead per function group, each with `Files:` and a `RED:`-like target list.
- **Strict xfail for found bugs.** Candidate: a convention in Loom's test recipes.
- **Full stop on missing measures.** Matches gate-don't-advise and loom-REQ-61 [CLAUDE.md "Gate, don't advise", .claude/rules/requirements.md].
- **Profiles schema with recorded command results.** Matches loom-w3uy's problem of unverified canonical commands [profiles/SCHEMA.md:20-22]. Candidate: profile-shaped tool knowledge behind `/audit-project --check=constitution`.

### Doesn't fit, or fits only with change

- **The VM.** Loom adopts the owner's own repo, so the trust model differs [INFERRED]. Running a mutation tool in the host repo still runs the code many times, which deserves an explicit owner choice.
- **The 90-minute clock and T+ checkpoints.** A demo device. Loom's work is bead by bead across sessions.
- **One orchestrating session that merges everything.** Loom's central-dispatch model is close, but a Loom bead closes on its own, not in a batch wrap [INFERRED].
- **Config isolation.** testFramer turns superpowers off and hides user CLAUDE.md [docs/decisions/config-isolation.md:13-18]. Loom turns them on [docs/decisions/loom.md:18-21]. A Loom-hosted test-quality run would need its own isolation for workers, or accept the context cost.
- **Language reach.** checked.py, writer.py and provenance.py are Python only. Mutation covers Python and Scala in the rig [section 2.3]. Loom's own code is bash, so none of this measures Loom itself without new work.
- **Cost.** 48 to 98 USD a run [rehearsals/demo-qs-3.md:34, demo-qs-2.md:29]. A per-repo audit at that cost needs the owner's go.

### Candidate Loom features, named only

1. `loom adopt` suite-health recon: tests run as declared, line, branch, mutation sample and checked-on-purpose, one screen.
2. A test-quality epic generator from open probes and survivors.
3. A close-time test-value gate: kept-only-if plus `fromsut`.
4. `Oracle:` and `Driver:` bead lines with a plan-time check.
5. A profile library for test tools with recorded results, feeding the constitution.
6. A strict-xfail bug-pin convention.
7. Checkpoint and replay for long Loom procedures.

## 7. UX signals for a Loom web UX

- **One-word answers from the page, the same path as typed words.** Page buttons post to an inbox, the session treats each line as the human's message, and replies show beside the command [skills/framer-run/SKILL.md:713-721, 758-763]. A Loom web UX could answer asks and gate reads this way.
- **Refuse a gate answer that doesn't name the bead under read.** Added after a beadless accept merged an unread bead [skills/framer-run/SKILL.md:718, git c6c94ab].
- **Read depth by kind.** Whole diff for shared code, brief and key lines for a test, with "diff" on request [skills/framer-gate/SKILL.md:182-211].
- **Unread cap.** Workers pause when too many beads wait for a read [PLAN_B.md:100-105, skills/framer-gate/SKILL.md:505].
- **Read queue for auto merges.** An auto-merged capability gets a summary via `ask.py explain` and waits in a queue the human reads when they can [docs/design/skills.md:272, README.md:109-111].
- **Status line with clock and counts.** One line, rewritten each step, such as `14:07 pre+6 recon 5/9 lanes, standup failed: port 5432 busy` [docs/design/skills.md:1185-1189].
- **Explore.** A treemap of files sized by statements and colored by coverage, per-file line counts before and after, a test page with why, proof, oracle and kills, and a per-function branch tree of checked decisions [README.md:119-127, git bf41922, c46ddf9].
- **Every code reference opens the function with real line numbers.** 180 links on one export, all checked [rehearsals/demo/code-view.md:1-10].
- **Ask panel with a read-only analyst.** It can read and grep, and its only write is `propose`, which files a proposal through the inbox [skills/framer-run/ask-analyst.md:1-11].
- **Report page as front door.** Four tiles, a bottom line built from fact claims, before and after per measure, one card per bug [rehearsals/demo/report.md:9-18].
- **Guided tour.** 14 stops gated on facts being present, and the export check fails on a broken stop [rehearsals/demo/guided-tour.md:7-15].
- **Plain English gate.** A jargon check fails on any rig word with no definition, plus a 116-term glossary [handoffs/2026-12-09-handoff.md:87].
- **Facts, prose records and a reviewer model.** Numbers are never typed into markdown [skills/framer-run/facts.py:2-8, review.py:1-9].
- **Cold-read panel brief.** Lenses, "report problems, not praise", findings with severity, place, quote, what a reader would get wrong and a fix [handoffs/transfer/panel-brief.md:1-25].

Cautions from the same runs:

- A banner told the user "The session isn't watching this page. Type the same words in the terminal" while the planner held the foreground [handoffs/2026-12-09-handoff.md:109].
- Stale page state could offer a read on a bead already back with a worker [rehearsals/demo-bp-pc.md:340-344].
- The export dropped facts.json for size while the page said every number was in it [rehearsals/demo/demo-qs-2-panel-1.md:15-17].

## 8. Open questions for Frank

1. Should Loom's test-quality work aim at repos with a mature suite? testFramer's gains there were under one line point a run.
2. Is checked-on-purpose the headline number you want Loom to show for a repo, or is mutation score?
3. Will a Loom test-quality pass run the owner's code many times on the host, or does Loom need a sandbox step first?
4. Who sits in the human seat in Loom: you live, or an agent with your recorded preferences, as every testFramer run did?
5. Should Loom borrow testFramer's code (checked.py, provenance.py, hotspots.sh) or only its conventions? docs/decisions/loom.md allows conventions only until rehearsals 1 to 3 pass, and own.32 is still open [docs/decisions/loom.md:3-9].
6. What spend per repo is acceptable for a brownfield audit? testFramer's runs cost 22 to 98 USD.
7. Is the Loom web UX for one person directing work, like testFramer's viewer, or a report someone else reads, like the export?

## What I couldn't determine

- testFramer's beads. I didn't run `bd` there. Bead ids cited come from handoffs and commit messages. The export lists 348 issues [`grep -c '"id"' handoffs/transfer/beads.jsonl` → 348].
- MemPalace holds no testFramer wing. Two searches returned only an owner-preferences drawer saying you want to return to "the test design problem" later [drawer_owner_preferences_74800b339bf7850b7bf3b8a6]. testFramer keeps its memories in bd (`bd remember`), 36 as of 2026-12-09 [git 0a17ab4 message].
- Whether the README's quick start works from a fresh clone. The README says it hasn't been tried [README.md:222].
- Why each pinned rig tool (jq, yq, parallel) was chosen. The repo doesn't say.

## Frank's notes on the findings, 2026-12-10

- **Finding 1 (starting suite decides the gain).** The runs aren't a clean comparison. Between the two repos there were substantive rig changes, including faster rounds to get more beads in and branching checks for deeper investigation. So the gap between the two repos may mean less than it looks.
- **Finding 3 (measures broke more than tests).** Confirmed as real.
- **Finding 4 (Frank never sat in the human seat).** True, with a reason. The demo repo was finance, outside Frank's expertise. On his own project, or at a company, he would ask the PM or the devs what the code was meant to do. The human seat belongs to whoever holds the intent, and that isn't always the operator.
- **Finding 5 (docs from data).** Emphatic: when all is done, the UX has to be programmatically generated. Captured as loom-REQ-63 (proposed).
