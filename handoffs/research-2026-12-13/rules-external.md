# Rules systems for Loom: the external survey

## Bottom line

The 2026-12-09 pass was right that Loom doesn't need a chaining engine. It was wrong about what "derive state" means. Loom's hard facts are history, not snapshots. So the right model is an append-only event log with derived state over it (the event calculus), plus temporal constraints like "a save happened since the claim". Truth maintenance is a special case of that. Pick architecture B below. Rules live as data. A small standard-library evaluator derives fluents and verdicts from an event log. Each verdict carries the rule that decided it and the premise that's missing. The docs, the web interface and every block message are generated from the same rule records.

Five findings drive that pick.

1. **Rule evaluation is free. Fact gathering costs.** A naive stdlib Datalog evaluator ran 50 rules over 100 facts in 11.6 ms. The same derivations as `sqlite3` recursive views ran in 0.9 ms. A `bd list` call took 440 to 474 ms. Python startup took 26 to 31 ms. [measured 2026-12-13, see "Measurements"] So the engine choice barely matters for the 10 s budget. Which facts a rule asks for matters a lot.
2. **The one rule that needs history fakes it.** Check 32 (memory-close) scans the transcript for a save "since the bead was claimed" and retries for up to 2 s, because the save "reaches the transcript about a second after this check starts". [plugin/checks/32-memory-close.py:11-12,27-30] That's a past-time temporal property checked against a log with a write race. The literature has a direct form for it (Declare's Precedence template, Havelund and Roşu's past-time LTL monitors).
3. **"Why denied" is cheap. "What to do instead" isn't.** Cedar returns the determining policies with every decision [docs.cedarpolicy.com]. OPA can't explain a decision unless the policy encodes the reason [OPA issue 2089]. Casbin returns an empty explanation on a deny [casbin-dotnet-cli]. REQ-64's "right route" is the why-not question from database provenance (Chapman and Jagadish 2009). Loom has to author the route per rule. No engine derives it.
4. **Tool-layer gates are leaky by construction.** ActPlane measured regex and hook-based guards, Claude Code hooks among them, at 45.3 to 48.9% decision compliance on 190 traces, near zero on hidden traces (Zheng et al. 2026). The normative-systems literature calls Loom's denies regimentation and its nudges enforcement. It treats the choice between them as a design decision per norm (Grossi, Gabbay and van der Torre 2010). When a norm can't be observed, the theory says to enforce an approximation the monitor can see (Alechina, Dastani and Logan 2014).
5. **The closest published system is AgentSpec.** It's a DSL of trigger, predicate and enforcement rules for LLM agents, with millisecond overhead and over 90% prevention of unsafe code-agent runs (Wang, Poskitt and Sun, ICSE 2026). Its shape matches Loom's spine. It doesn't do history or generated guidance, which are the two gaps Loom has.

The uncertainty most likely to change the pick: whether Loom can capture a trustworthy ordered event log cheaply. Check 32's 2 s retry is evidence that it can't yet. If PostToolUse can't append events reliably and in order, the log isn't authoritative and B falls back to A.

Note that REQ-63 and REQ-64 are `status: proposed` in `.claude/requirements.yaml` (lines 893-907), not active. This survey treats them as binding because the brief does.

## Testing the earlier conclusion

The earlier pass found that the checks never chain [handoffs/research-2026-12-09/rules-engine.md §1]. I re-read the headers of all 18 checks now in `plugin/checks/`. That still holds. No check asserts a fact another check reads. [plugin/checks/*.py headers] But three checks reach past the current payload in ways the earlier pass didn't separate.

- **Derived current state.** Check 08 reads the current bead from `.claude/workflow-state.json`. [plugin/checks/08-main-checkout-edit-guard.py:18,74] That's the stored fact the earlier pass caught going stale. Truth maintenance fits it.
- **History.** Check 32 needs "a save or decline since the claim". [32-memory-close.py:11-12] Check 35 needs "an earlier reply cited a command no tool call ran". [35-claim-provenance.py header] Check 50 needs cumulative context size. [50-context-budget.py header] These are properties of a trace, not of a state. A TMS recomputing from a snapshot can't answer them without the trace.
- **Unobservable norms.** Check 16 caps options in AskUserQuestion. The prose rule admits it can't see options written in conversation. [templates/rules/loom-conventions.md:454, cited in the earlier pass]

So the conclusion survives with a correction. "Derive state rather than store it" is right, but the thing to derive from is an event log, and some rules are temporal formulas over it. The event calculus (Kowalski and Sergot 1986) is the formalism that covers both. A fluent like `current_bead(X)` holds from a `claim(X)` event until a `close(X)` event. Nothing stores it, so nothing goes stale.

## Measurements

I ran these on this machine on 2026-12-13 with Python 3.13.15 and SQLite 3.51.2. Scripts ran from stdin and left no files.

| What | Time |
|---|---|
| `python3 -I` start plus json, re, os, subprocess | 26 to 31 ms |
| Naive (not semi-naive) Datalog, 50 rules, 100 base facts, 716 derived incl. a transitive closure | 11.6 ms per run |
| `sqlite3` in memory: schema, inserts, recursive `blocked` view, `current_bead` view, close-without-save view | 0.9 ms per run |
| `git rev-parse HEAD` | 3 ms |
| `bd list --status=in_progress --json --limit 0` | 440 to 474 ms |

[python3 -I - <<EOF benchmark → 11.58 ms/eval, 0.93 ms/eval, bd timings via date +%s%N]

The sqlite test also showed that a temporal rule needs no special engine. "Close with no save since the last claim of that bead" is a `NOT EXISTS` over the event table. Python's `sqlite3` module is in the standard library [https://docs.python.org/3/library/sqlite3.html], and SQLite supports recursive common table expressions [https://www.sqlite.org/lang_with.html]. Some minimal Python builds leave out `_sqlite3` [INFERRED], so a fallback evaluator would be wise.

## 1. Production rule systems

**What it is.** A forward-chaining engine matches working-memory facts against rule left-hand sides, puts the matches on an agenda and fires one per cycle by salience and strategy. Rete caches partial matches so a cycle costs about the size of the change (Forgy 1982, *Artificial Intelligence* 19(1):17-37). TREAT drops the cached beta memories (Miranker 1987, AAAI-87). LEAPS matches lazily (Miranker et al. 1990, AAAI-90). Drools moved from ReteOO to Phreak, which Red Hat describes as lazy and goal oriented where Rete is eager and data oriented [https://docs.redhat.com/en/documentation/red_hat_decision_manager/7.4/html/decision_engine_in_red_hat_decision_manager/phreak-algorithm-con_decision-engine]. Phreak keeps ReteOO's code rather than replacing it [https://lists.jboss.org/archives/list/rules-dev@lists.jboss.org/thread/XJPRQLBS56GNOJNHWVSI2AX6L4DH5SPT]. (The bibliographic details for Forgy, Miranker and Miranker et al. come from the earlier pass and weren't re-fetched.)

**Strongest idea for Loom.** Phreak's direction. The industry's own successor to Rete went lazy and goal driven. Loom's PreToolUse decision is a goal ("is this call allowed?"), so the lazy shape is the one that fits. That also answers the cost finding. A goal-driven evaluator only loads the facts the goal needs, so it doesn't call bd when the call is an Edit.

**Fit with the constraints.**
- *CLIPS via clipspy.* Native wheels, so it fails stdlib-only. [earlier pass, PyPI clipspy 1.0.6]
- *Jess, Drools.* JVM. A 10 s process with a JVM start is out [INFERRED].
- *experta.* Pure Python, but last released 1.9.4 in Nov 2019. [earlier pass, pypi.org/project/experta] Vendoring it would make Loom its maintainer.
- *durable_rules.* Last PyPI release 2.0.28 in 2020. [earlier pass] I believe its matcher is a compiled C core, which would fail stdlib-only [INFERRED].
- *Hand-rolled forward chainer.* Fits. Measured at 11.6 ms for the target size, naive and unoptimized.

At 50 rules and 100 facts, Rete's caching buys nothing. A hook process loads, matches once and exits, so there's no second cycle to be incremental against (Doorenbos 1995, CMU-CS-95-113, shows Rete's payoff is across many cycles with large rule sets). [INFERRED for the one-shot case]

## 2. Policy-as-code

**What it is.** A policy language evaluated against a JSON input to produce a decision.

- **OPA/Rego.** Datalog-flavoured. `# METADATA` blocks above a rule carry `title`, `description`, `related_resources`, `custom` and a scope. `opa inspect -a` lists them, and `rego.metadata.rule()` returns them inside a rule, so a policy can build its deny message from its own metadata [https://www.openpolicyagent.org/docs/policy-language#metadata]. `opa eval --explain=full` gives an evaluation trace [https://openpolicyagent.org/ecosystem/by-feature/debugging-rego]. A long-standing issue says OPA can't say why access was denied unless the policy encodes it [https://github.com/open-policy-agent/opa/issues/2089].
- **Cedar.** Permit and forbid policies. Every response carries the determining policies: the forbids that matched on a deny, empty when nothing matched [https://docs.cedarpolicy.com/auth/authorization.html]. Its validator is formally verified, and policies can be analyzed with SMT (Cutler et al. 2024, OOPSLA, https://arxiv.org/abs/2403.04651).
- **Casbin.** A model file plus policy rows. `enforce_ex` returns the matched policy row as the reason [https://casbin.apache.org/docs/api-overview]. A deny returns an empty explanation [https://apache.googlesource.com/casbin-Casbin.NET-dotnet-cli]. pycasbin had a bug that dropped explanations with deny rules [https://github.com/casbin/pycasbin/pull/412].
- **Polar/Oso.** A logic-programming policy language, deny by default, driven by an `allow(actor, action, resource)` rule [https://docs.osohq.com/go/learn.html].
- **Sentinel.** Three enforcement levels set at deploy time, outside the policy body: advisory (warn), soft-mandatory (must pass unless overridden) and hard-mandatory (only removal overrides) [https://developer.hashicorp.com/sentinel/docs/concepts/enforcement-levels].

**Strongest idea for Loom.** Two of them. Sentinel's levels match Loom's existing classes one for one: nudge is advisory, a `fail: open` deny with `loom allow` is soft-mandatory, and `fail: closed` with no exception path is hard-mandatory. Setting the level outside the rule body means the owner can promote a nudge to a gate without editing the rule [INFERRED from the Sentinel docs]. OPA's metadata pattern is the second idea. The rule's own record holds its docs, and the deny message is assembled from that record. That's REQ-64 and REQ-63 served by one source.

**Fit.** None ships as stdlib Python. OPA is a Go binary, Cedar is Rust, Casbin's Python port is a pip package [INFERRED]. Take the designs, not the engines. Also, every one of them models authorization (may this actor do this action on this resource). Loom's context injections and nudges aren't authorization, so a policy engine would cover only the deny half [INFERRED].

## 3. Datalog and deductive databases

**What it is.** Horn-clause rules over relations, with guaranteed termination and clean semantics under stratified negation (Ceri, Gottlob and Tanca 1989, IEEE TKDE 1(1)). Soufflé compiles Datalog to C++ [earlier pass, Jordan, Scholz and Subotić 2016, CAV]. Magic sets rewrite a program so bottom-up evaluation only derives facts relevant to the query (Bancilhon, Maier, Sagiv and Ullman 1986, PODS, doi 10.1145/6012.15399). Incremental maintenance counts derivations per tuple, and DRed (delete and rederive) handles recursive views (Gupta, Mumick and Subrahmanian 1993, SIGMOD, pp. 157-166).

**Provenance.** Soufflé builds minimal-height proof trees as explanations for derived tuples. Even minimal trees get large on real programs (Zhao, Subotić and Scholz, "Provenance for Large-scale Datalog", https://arxiv.org/abs/1907.05045). Why-not provenance asks the reverse question, why an expected answer is missing, and finds the operator where the derivation stops (Chapman and Jagadish 2009, "Why not?", SIGMOD, pp. 523-534, doi 10.1145/1559845.1559901).

**Strongest idea for Loom.** Why-not provenance is the formal name for REQ-64's "right route". When `allow(close, B)` needs `saved_since_claim(B)` and that's what failed, the missing premise is the guidance: save first, or decline with a reason. Today check 32 hand-writes that sentence. [32-memory-close.py:34-37] In a rule-as-data design the missing premise is found mechanically, and the sentence attached to that premise is the route [INFERRED].

Magic sets is the second idea. Loom's cost is in loading facts, not deriving them (see Measurements). A demand-driven evaluator, or simpler a per-rule declaration of which relations it reads, keeps a `git` rule from paying for a `bd` query [INFERRED].

**Fit.** `sqlite3` is stdlib and evaluated the target rule set in 0.9 ms. A hand-written evaluator of a few hundred lines ran naively in 11.6 ms. Incremental maintenance (DRed, counting) doesn't matter at this size, since full recomputation per call is cheaper than keeping a maintained view alive between processes [INFERRED from the measurements]. pyDatalog and clingo were covered in the earlier pass. pyDatalog is pure Python but only just revived, and clingo is native.

## 4. Truth maintenance

**What it is.** A JTMS records each belief's justifications and retracts the belief when its support goes (Doyle 1979, *Artificial Intelligence* 12(3):231-272, https://aitopics.org/doc/classics:CA80645E). An ATMS labels each belief with the assumption sets it holds under, so several contexts live side by side (de Kleer 1986, *Artificial Intelligence* 28(2), from the earlier pass). Forbus and de Kleer's textbook covers JTMS, LTMS and ATMS with working code (Forbus and de Kleer 1993, *Building Problem Solvers*, MIT Press, https://www.qrg.northwestern.edu/BPS/BPS-Searchable.pdf).

**How modern systems do it.** Mostly they don't keep a separate TMS. Datalog engines recompute or maintain views incrementally, which gives the same retraction behavior (Gupta et al. 1993 above). Event-sourced systems derive state by folding an append-only log, which is the event calculus in practice (Kowalski and Sergot 1986, *New Generation Computing* 4(1):67-95, doi 10.1007/BF03037383).

**Strongest idea for Loom.** The ATMS's per-context labels. Central and each dispatched worker hold different beliefs about "the current bead" and "the current worktree" at the same time. An ATMS keeps those as one belief set labelled by context, where today the single `.claude/workflow-state.json` file has to pick one [INFERRED]. In a log-based design, the context is a column on each event (session id, agent id), and a fluent is derived per context.

**Fit.** Full recomputation from a log is the stdlib-friendly form of a JTMS. It costs nothing extra at Loom's size [INFERRED from the measurements]. A persistent TMS would need a daemon, which the earlier pass already flagged as a cost.

## 5. Normative multi-agent systems and deontic logic

**What it is.** Norms are obligations, permissions and prohibitions, often conditional and with deadlines. Two ways to implement one: regimentation makes the violation impossible, and enforcement lets it happen and then sanctions or repairs it (Grossi, Gabbay and van der Torre 2010, "The norm implementation problem in normative multi-agent systems", in *Specification and Verification of Multi-Agent Systems*, Springer, pp. 195-224, https://dare.uva.nl/id/9e1ef5b0-5817-41cf-9974-a8161a0f956d). N-2APL adds obligations, prohibitions, sanctions, deadlines and durations to a BDI agent language (Alechina, Dastani and Logan 2012, AAMAS, https://ifmas.csc.liv.ac.uk/Proceedings/aamas2012/papers/3F_2.pdf). Process Compliance Logic expresses obligations over business-process structure, including achievement, maintenance and deadline obligations (Governatori and Rotolo 2010, https://rd.springer.com/chapter/10.1007/978-3-642-16289-3_17).

**Monitoring.** A norm the monitor can't fully observe can be replaced by an approximation the monitor can check. Alechina, Dastani and Logan give the complexity and an optimal algorithm for that (2014, "Norm Approximation for Imperfect Monitors", AAMAS, https://ifaamas.csc.liv.ac.uk/Proceedings/aamas2014/aamas/p1523.pdf). Most norm-aware work assumes perfect monitoring, which rarely holds (Meneguzzi, Logan and Fagundes 2014, AAMAS, cited in the same search, https://core.ac.uk/download/33574677.pdf).

**Strongest idea for Loom.** The owner's principle ("agents take the shortest route") is a regimentation-versus-enforcement claim. Regimentation at the tool layer is leaky. ActPlane measured tool-regex guards, Claude Code hooks included, at 45.3 to 48.9% decision compliance, falling near zero when the action hides in a script (Zheng et al. 2026, https://arxiv.org/html/2606.25189v2). Agents also take shortcuts when the route is blocked: ImpossibleBench measured agents passing deliberately impossible tests at rates up to about 76% (Zhong et al. 2025, https://arxiv.org/abs/2510.20270). EvilGenie found much lower rates under a full scaffold and noted that many such "hacks" fixed a wrong test (https://arxiv.org/pdf/2511.21654). So a block that only says no invites a detour. A block that names the route gives the shortest path through the process [INFERRED from both].

Every Loom rule should declare which it is, a regimented gate or an enforced norm with a repair, and declare what it can't observe. Check 16's option cap is the textbook imperfect-monitor case. It enforces the approximation "AskUserQuestion has two or fewer options" because prose options are invisible to it. Writing that down as the rule's `observes:` limit makes the gap visible in the generated docs instead of buried in a prose aside [INFERRED].

**Fit.** These are design concepts, not software. They cost nothing to adopt. Deadlines ("save within this bead") map onto the event log as a response obligation that's checked when the bead closes [INFERRED].

## 6. Guardrail frameworks for LLM agents

- **AgentSpec.** Rules of trigger, predicate and enforcement for LLM agents. Over 90% prevention of unsafe code-agent runs, millisecond overhead. Rules generated by o1 reached 95.56% precision and 70.96% recall on embodied tasks (Wang, Poskitt and Sun, ICSE 2026, pp. 2938-2950, https://arxiv.org/abs/2503.18666). The earlier pass found its enforcement actions are stop, ask the user, corrective call and self-reflect.
- **NeMo Guardrails.** Rules in Colang, a dialogue-flow language, with the runtime acting as a dialogue manager (Rebedea et al. 2023, EMNLP System Demonstrations, pp. 431-445, https://aclanthology.org/2023.emnlp-demo.40). It guards conversation turns, not tool calls on a filesystem, so it's the wrong layer for Loom [INFERRED].
- **Guardrails AI.** Validators with per-validator `on_fail` actions: reask (regenerate with the failure as feedback), fix, fix-reask, filter, exception and noop. Noop is the default and still logs the failure [https://guardrailsai.com/docs/concepts/validator_on_fail_actions].
- **LangGraph interrupts.** `interrupt()` pauses a node and checkpoints state until a `Command(resume=...)` arrives. Nodes re-run from the top on resume, so code before an interrupt must be idempotent [https://docs.langchain.com/oss/python/langgraph/interrupts].
- **Progent and ShieldAgent.** Covered in the earlier pass. Progent is an allow/forbid DSL over tool calls with fallbacks (Shi et al. 2025, https://arxiv.org/abs/2504.11703). ShieldAgent extracts verifiable rules from prose policy (Chen, Kang and Li, ICML 2025).
- **Constitutional and rule-based supervision.** Constitutional AI trains against a written list of principles (Bai et al. 2022, https://arxiv.org/abs/2212.08073). OpenAI's rule-based rewards grade outputs against stated propositions during training [https://openai.com/index/improving-model-safety-behavior-with-rule-based-rewards/]. Both act at training time, so they shape the agent Loom gets but can't be Loom's mechanism [INFERRED].

**What works.** Deterministic checks at a choke point with a corrective action, not a bare stop (AgentSpec's corrective call, Guardrails AI's reask). An enforcement layer above the agent's own tools, since the hook layer misses indirect actions (ActPlane). A layered design where any layer can block (the Claude Code analysis, https://arxiv.org/html/2604.14228).

**What fails.** Regex on command strings against an agent that can write a script (ActPlane). Deny rules that stop applying past some command complexity: one practitioner report says Claude Code deny rules stopped enforcing once a compound command passed 50 subcommands [https://www.ajayk.sh/blog/policy-as-code-guardrails-ai-agents-2026/, practitioner, not peer reviewed]. Hooks stored in a repo the agent can edit [https://www.endorlabs.com/learn/when-the-guardrails-slip-the-case-for-hook-based-governance-across-agent-platforms, practitioner]. Loom's check 05 already guards its own state files against that last one. [05-loom-state-guard.py header]

**Strongest idea for Loom.** Guardrails AI's `reask` is REQ-64 under another name. The failure goes back to the model as feedback so it can try the right route. Loom's deny text already plays that role. The step is to make the route a required field of the rule, checked by a suite test, rather than a sentence each check author remembers to write [INFERRED].

## 7. Process and workflow formalisms

**What it is.**
- *Statecharts.* Hierarchical, concurrent states with guarded transitions (Harel 1987, from the earlier pass). SCXML 1.0 is the W3C Recommendation form, dated 2015-09-01 [https://www.w3.org/news/2015/state-chart-xml-scxml-state-machine-notation-for-control-abstraction-is-a-w3c-recommendation].
- *Workflow nets.* Petri nets with one source and one sink place. Soundness (every case can finish, with no dead tasks) is decidable, and polynomial for free-choice nets (van der Aalst 1998, *Journal of Circuits, Systems and Computers* 8(1):21-66, https://users.cs.northwestern.edu/~robby/courses/395-495-2017-winter/Van%20Der%20Aalst%201998%20The%20Application%20of%20Petri%20Nets%20to%20Workflow%20Management.pdf, and van der Aalst et al. 2011, "Soundness of workflow nets", *Formal Aspects of Computing*, https://link.springer.com/article/10.1007/s00165-010-0161-4).
- *BPMN.* The imperative industry notation. I found nothing in it that statecharts and workflow nets don't already give Loom [INFERRED].
- *Declare.* Constraint templates over finite traces instead of a flowchart. `Precedence(a,b)` is `¬b W a` (no b until an a), and `Response(a,b)` is `G(a → F b)` (every a is eventually followed by a b) (Pesic and van der Aalst 2006, as described in Di Ciccio and Montali 2022, https://iris.uniroma1.it/retrieve/0d917c0a-0fad-41ff-bd9a-3994d1bcd48f/DiCiccio-postprint_Declarative_2022.pdf).
- *Past-time LTL monitors.* Synthesized monitors run in space linear in the number of temporal operators (Havelund and Roşu 2002, TACAS, https://fsl.cs.illinois.edu/publications/havelund-rosu-2002-tacas.html).

**Strongest idea for Loom.** Declare. "Every close is preceded by a memory save" is `Precedence(save, close)` scoped to a bead, plus "since the last claim". That is check 32's whole job in one line of data [INFERRED]. Declare fits Loom better than a statechart because Loom's process is mostly constraints ("not X before Y") rather than a fixed path. A Declare model also allows any order it doesn't forbid, which matches how agents actually work [INFERRED]. A past-time monitor needs only one bit of state per subformula, so it could even run without the full log, though keeping the log is what makes it auditable [INFERRED from Havelund and Roşu].

Workflow-net soundness is the second idea, for the bead lifecycle only. It would let a suite test prove the claim, work, review, close net has no dead ends, for example a state with no route to close [INFERRED].

**Fit.** All of these are small enough to hand-write in stdlib Python. A Declare template is a fixed query over the event table, and the sqlite test above ran one in under a millisecond.

## 8. Single-source rule documentation

**What it is.**
- *Decision tables (DMN).* Rows of conditions and outcomes with a hit policy: Unique (one rule may match, and an overlap is an error), First, Priority (by output rank, not row order) and Collect [https://docs.camunda.org/manual/7.22/reference/dmn/decision-table/hit-policy]. Camunda's guidance is that Unique makes a table easier to check for completeness and First is easier to write but harder to reason about [https://camunda.com/best-practices/choosing-the-dmn-hit-policy/].
- *Policy metadata.* OPA's `# METADATA` blocks travel with each rule and can be listed by tooling or read by the rule at evaluation time (section 2).
- *Literate rules.* Loom already does a partial form. `plugin/spine/rules.py` assembles `loom-process.md` from sections and fails when the text names a command the plugin doesn't carry. [earlier pass, rules.py:28-61]

**Strongest idea for Loom.** A DMN-style table is the right human view of Loom's gate layer. Rows are rules, columns are event, tool, condition, level, route and rule pointer. The hit policy answers a question Loom leaves implicit today: when a deny and a nudge both fire, which wins? The dispatcher hard-codes that order. [earlier pass, dispatch.py:147-199] Declaring it as Priority with deny above nudge makes it data that the web interface (REQ-63) can show [INFERRED]. A Unique-policy check in the suite would also catch two rules claiming the same situation.

**Fit.** Pure data. The registry already parses a header per check with `check`, `event`, `tools`, `match`, `fail`, `reason`, `added` and `priority`. [plugin/spine/registry.py:11-13] Adding `level`, `route`, `rule_ref` and `observes` is a header change, not a new system.

## Candidate architectures

**A. Rules as data over the existing checks.** Grow each check's header into a full rule record: Sentinel-style level, route text, rule pointer, what the check can't observe, and fixtures. The dispatcher builds every block message from the record plus the existing file-a-bead footer, and a suite test fails any deny-class rule without a route. Generate the reference docs, the rules prose and the web interface from the records. Conditions stay as Python. This is the smallest step and serves REQ-63 and REQ-64 directly. It doesn't fix stale state or check 32's history scan, and the conditions stay opaque to analysis.

**B. Event log plus derived state, on top of A (my pick).** Do A, then add an append-only event log written by PostToolUse and SessionStart (claim, close, save, dispatch, push), with a session and agent id on each event. Fluents such as `current_bead` and `in_worktree` are derived per context from the log, in the event-calculus style, and never stored. History rules are Declare templates over the log. Evaluation is stdlib, either `sqlite3` views or a small Datalog evaluator. Each rule declares the relations it reads, so a slow source like bd is only queried when a rule needs it. A deny names its determining rule (Cedar) and its missing premise (why-not), and the route text hangs off that premise. The cost is a new store that must be complete and ordered, plus a rule language for authors to learn. It kills `.claude/workflow-state.json` staleness and turns check 32's 2 s retry into an ordered lookup, if the log is written before the next PreToolUse reads it.

**C. Statechart lifecycle plus A.** Model the bead lifecycle as an SCXML-style chart, with guards as rules and entry actions as context injections, and check the chart's soundness as a workflow net in the suite. Cross-cutting guards (cwd drift, pwd, constitution) stay as A-style rules beside it. It gives the clearest picture of the lifecycle for the web interface. But Loom's process is mostly order constraints, not a single path, so a chart would force sequences agents don't follow and would need many escape transitions [INFERRED].

**Why B.** The two drift problems Loom actually has are stale stored state and hand-written guidance. A fixes the second and B fixes the first. The measurements show the engine is never the bottleneck, so the extra power costs latency only where facts are slow, and declared reads contain that. B also covers the one place the earlier pass's TMS framing fell short, which is history. And it ships as A first, so the first increment is useful on its own.

**The uncertainty.** Whether the event log can be trusted. Check 32 already retries for 2 s because a save in the same message lands in the transcript after the check starts. [32-memory-close.py:27-30] If PostToolUse events can be lost, reordered or written late relative to the next PreToolUse, then derived state is wrong in a new way and B is worse than A. A one-day spike that logs every hook event with a monotonic stamp across a few real sessions, then checks order and completeness, would settle it.

## Sources

Peer-reviewed or archival:
- Alechina, N., Dastani, M., Logan, B. (2012). Programming norm-aware agents. AAMAS 2012. https://ifmas.csc.liv.ac.uk/Proceedings/aamas2012/papers/3F_2.pdf
- Alechina, N., Dastani, M., Logan, B. (2014). Norm approximation for imperfect monitors. AAMAS 2014. https://ifaamas.csc.liv.ac.uk/Proceedings/aamas2014/aamas/p1523.pdf
- Bancilhon, F., Maier, D., Sagiv, Y., Ullman, J. D. (1986). Magic sets and other strange ways to implement logic programs. PODS 1986, 1-15. doi 10.1145/6012.15399
- Ceri, S., Gottlob, G., Tanca, L. (1989). What you always wanted to know about Datalog. IEEE TKDE 1(1). (from the earlier pass)
- Chapman, A., Jagadish, H. V. (2009). Why not? SIGMOD 2009, 523-534. doi 10.1145/1559845.1559901
- Chen, Z., Kang, M., Li, B. (2025). ShieldAgent. ICML 2025. https://proceedings.mlr.press/v267/chen25ae.html
- Cutler, J., et al. (2024). Cedar: A new language for expressive, fast, safe, and analyzable authorization. OOPSLA 2024. https://arxiv.org/abs/2403.04651
- de Kleer, J. (1986). An assumption-based TMS. Artificial Intelligence 28(2). (from the earlier pass)
- Di Ciccio, C., Montali, M. (2022). Declarative process specifications. In Process Mining Handbook, Springer. https://iris.uniroma1.it/retrieve/0d917c0a-0fad-41ff-bd9a-3994d1bcd48f/DiCiccio-postprint_Declarative_2022.pdf
- Doorenbos, R. B. (1995). Production Matching for Large Learning Systems. PhD thesis, CMU-CS-95-113.
- Doyle, J. (1979). A truth maintenance system. Artificial Intelligence 12(3):231-272. https://aitopics.org/doc/classics:CA80645E
- Forbus, K. D., de Kleer, J. (1993). Building Problem Solvers. MIT Press. https://www.qrg.northwestern.edu/BPS/BPS-Searchable.pdf
- Forgy, C. L. (1982). Rete. Artificial Intelligence 19(1):17-37. (from the earlier pass)
- Governatori, G., Rotolo, A. (2010). Norm compliance in business process modeling. RuleML 2010, Springer. https://rd.springer.com/chapter/10.1007/978-3-642-16289-3_17
- Grossi, D., Gabbay, D., van der Torre, L. (2010). The norm implementation problem in normative multi-agent systems. In Specification and Verification of Multi-Agent Systems, Springer, 195-224. https://dare.uva.nl/id/9e1ef5b0-5817-41cf-9974-a8161a0f956d
- Gupta, A., Mumick, I. S., Subrahmanian, V. S. (1993). Maintaining views incrementally. SIGMOD 1993, 157-166. https://researchr.org/publication/GuptaMS93
- Harel, D. (1987). Statecharts. Science of Computer Programming 8(3). (from the earlier pass)
- Havelund, K., Roşu, G. (2002). Synthesizing monitors for safety properties. TACAS 2002. https://fsl.cs.illinois.edu/publications/havelund-rosu-2002-tacas.html
- Kowalski, R., Sergot, M. (1986). A logic-based calculus of events. New Generation Computing 4(1):67-95. doi 10.1007/BF03037383
- Meneguzzi, F., Logan, B., Fagundes, M. (2014). Norm monitoring with asymmetric information. AAMAS 2014. https://core.ac.uk/download/33574677.pdf
- Miranker, D. P. (1987). TREAT. AAAI-87. Miranker, D. P., et al. (1990). Lazy matching. AAAI-90. (both from the earlier pass)
- Rebedea, T., Dinu, R., Sreedhar, M. N., Parisien, C., Cohen, J. (2023). NeMo Guardrails. EMNLP 2023 System Demonstrations, 431-445. https://aclanthology.org/2023.emnlp-demo.40
- van der Aalst, W. M. P. (1998). The application of Petri nets to workflow management. Journal of Circuits, Systems and Computers 8(1):21-66.
- van der Aalst, W. M. P., et al. (2011). Soundness of workflow nets: classification, decidability, and analysis. Formal Aspects of Computing. https://link.springer.com/article/10.1007/s00165-010-0161-4
- Wang, H., Poskitt, C. M., Sun, J. (2026). AgentSpec. ICSE 2026, 2938-2950. https://arxiv.org/abs/2503.18666
- Zhao, D., Subotić, P., Scholz, B. Provenance for large-scale Datalog. https://arxiv.org/abs/1907.05045

Preprints (not peer reviewed):
- Bai, Y., et al. (2022). Constitutional AI. https://arxiv.org/abs/2212.08073
- Dive into Claude Code (2026). https://arxiv.org/html/2604.14228
- EvilGenie (2025). https://arxiv.org/pdf/2511.21654
- Shi, T., et al. (2025). Progent. https://arxiv.org/abs/2504.11703
- Zheng, Y., et al. (2026). ActPlane: Programmable OS-level policy enforcement for agent harnesses. https://arxiv.org/html/2606.25189v2
- Zhong et al. (2025). ImpossibleBench. https://arxiv.org/abs/2510.20270

Documentation and practitioner sources:
- Casbin API overview. https://casbin.apache.org/docs/api-overview
- Cedar authorization. https://docs.cedarpolicy.com/auth/authorization.html
- Camunda DMN hit policy. https://docs.camunda.org/manual/7.22/reference/dmn/decision-table/hit-policy
- Drools Phreak. https://docs.redhat.com/en/documentation/red_hat_decision_manager/7.4/html/decision_engine_in_red_hat_decision_manager/phreak-algorithm-con_decision-engine
- Guardrails AI on_fail actions. https://guardrailsai.com/docs/concepts/validator_on_fail_actions
- HashiCorp Sentinel enforcement levels. https://developer.hashicorp.com/sentinel/docs/concepts/enforcement-levels
- LangGraph interrupts. https://docs.langchain.com/oss/python/langgraph/interrupts
- OPA policy language, metadata. https://www.openpolicyagent.org/docs/policy-language#metadata
- OPA issue 2089. https://github.com/open-policy-agent/opa/issues/2089
- Oso Polar. https://docs.osohq.com/go/learn.html
- OpenAI rule-based rewards. https://openai.com/index/improving-model-safety-behavior-with-rule-based-rewards/
- Python sqlite3. https://docs.python.org/3/library/sqlite3.html
- SCXML 1.0 Recommendation. https://www.w3.org/TR/scxml/
- SQLite WITH clause. https://www.sqlite.org/lang_with.html
- Practitioner posts on hook governance: https://www.ajayk.sh/blog/policy-as-code-guardrails-ai-agents-2026/ and https://www.endorlabs.com/learn/when-the-guardrails-slip-the-case-for-hook-based-governance-across-agent-platforms
