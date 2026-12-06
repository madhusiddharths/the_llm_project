# How Small Can a Tool Router Go?

Distilling frontier tool-calling into small local models, and measuring where
end-to-end agent reliability breaks.

> _Build in progress — Week 0 of 4. Ships Oct 11. Delete this line at ship._

---

## 1. Results

<!-- Cells fill in as runs land. Blank = not run yet. "cut" = deliberately not
     run, say so in §7. Never hand-edit a number that a run should produce. -->

Harness: tau2-bench, retail domain. Teacher: TBD (see configs/base.yaml).
Students: Qwen2.5 + LoRA, one adapter per model size, each evaluated against all
three catalogs.

**Gate 1 was missed, and the project continued.** The plan's first gate asked for
the teacher to reach ≥50% task success on the eval tasks and for ≥1,200 clean
(state, action) pairs. The teacher (Nemotron 3 Ultra) reached 47.4% at decision
time (139 of 293 episodes; 48.0% once all 300 ran), and the training harvest gave
1,099 teacher decisions, so both halves missed, by 2.6 points and 101 pairs. I
stayed on tau2-bench retail and did not take the pre-planned BFCL fallback: the
gate existed to catch tau2 harness friction eating the first week, which did not
happen; moving would have cost about a week plus a full re-harvest; and the
teacher could have missed 50% there too. The consequence is that every student
here is distilled from a teacher that fails about half its tasks.

| Model | Catalog | Step agreement | Tool-name acc. | Task success | pass^5 | Cost / 100 tasks | p99 latency |
|---|---:|---:|---:|---:|---:|---:|---:|
| Teacher (baseline) | 16 | — | — | | | | — |
| Teacher (baseline) | 40 | — | — | | | | — |
| Teacher (baseline) | 80 | — | — | | | | — |
| Qwen2.5-0.5B zero-shot | 80 | | | | | | |
| Qwen2.5-0.5B + LoRA | 16 | | | | | | |
| Qwen2.5-0.5B + LoRA | 40 | | | | | | |
| Qwen2.5-0.5B + LoRA | 80 | | | | | | |
| Qwen2.5-1.5B zero-shot | 80 | | | | | | |
| Qwen2.5-1.5B + LoRA | 16 | | | | | | |
| Qwen2.5-1.5B + LoRA | 40 | | | | | | |
| Qwen2.5-1.5B + LoRA | 80 | | | | | | |
| Qwen2.5-3B + LoRA (Stage B) | 16 | | | | | | |
| Qwen2.5-3B + LoRA (Stage B) | 40 | | | | | | |
| Qwen2.5-3B + LoRA (Stage B) | 80 | | | | | | |

Step agreement and tool-name accuracy are teacher-forced; task success and
pass^5 are free-running over 5 seeds with 95% CIs. Definitions are fixed in the
plan and do not move once a cell is filled.

**Argument matching** is reported normalized (lowercase, whitespace stripped,
numeric tolerance 0, key order ignored). Strict exact-match:

| Model | Catalog | Step agreement (strict) |
|---|---:|---:|
| Qwen2.5-0.5B + LoRA | 80 | |
| Qwen2.5-1.5B + LoRA | 80 | |

### Escalation sweep (Stage D)

Best small model (Qwen2.5-3B + LoRA, SFT), catalog 80, routing each turn to the
teacher when the student's step confidence is below the threshold. Simulator and
judge: Nemotron 3.5 Super (epoch 2, see §7). 60 tasks x 5 seeds = 300 episodes per
row; task success is the mean over seeds with a 95% t-interval (`make eval`).

| Threshold | Turns escalated | Teacher calls / episode | Task success (95% CI) | pass^5 | % of teacher success | % of teacher calls |
|---:|---:|---:|---:|---:|---:|---:|
| never escalate | 0% | 0 | 1.7% (−0.4 to 3.7) | 0.0% | 3% | 0% |
| 0.50 | 13.4% | 1.7 | 9.7% (3.9 to 15.4) | 0.0% | 16% | 14% |
| 0.70 | 38.5% | 4.8 | 27.0% (22.5 to 31.5) | 6.7% | 45% | 39% |
| 0.85 | 66.9% | 8.1 | 44.0% (38.6 to 49.4) | 20.0% | 73% | 66% |
| 0.95 | 88.1% | 10.5 | 54.3% (51.2 to 57.5) | 31.7% | 90% | 86% |
| teacher only | 100% | 12.2 | 60.3% (56.4 to 64.3) | 36.7% | 100% | 100% |

Every teacher and simulator call ran on OpenRouter's free tier, so cost is counted
in teacher calls, not dollars. "Teacher calls / episode" for the teacher-only row is
the mean agent turns over its 317 recorded episodes (including re-runs). Success
rises roughly in step with the share of turns handed to the teacher: there is no
threshold where a small fraction of escalations buys most of the teacher's success.

### Preference tuning: why DPO was stopped (Stage E)

DPO was meant to fix the SFT students' main mistakes using pairs built from their
own errors on training states: the teacher's action as "chosen", the student's
wrong action as "rejected". It was stopped at its kill gate on 2026-10-28 after two
runs, because neither beat SFT at any size.

- **Run 1 (plain DPO) collapsed to never calling a tool.** 1.5B fell to 0.0% step
  agreement at catalog 80 (SFT 38.1%): every completion was a text reply. The
  first-token probability of `<tool_call>` dropped from ~0.95 to ~0.0003, and
  PyTorch and MLX agreed, so it was not a loading bug. The training metrics looked
  perfect (reward accuracy 1.0, loss 0.69 -> 0.36).
- **Why it collapsed.** In a pair of two different tool calls, both sides start
  with the same `<tool_call>` token, so its gradient cancels. In "replied when it
  should have called" pairs the token is on the chosen side, and in "called when it
  should have replied" pairs it is on the rejected side. The second kind
  outnumbered the first about 3 to 1 (1.5B: 122 vs 46), and plain DPO only pushes
  the *gap* between chosen and rejected, with nothing holding up the chosen side's
  own likelihood. The cheapest way to widen every gap was to drain `<tool_call>`
  everywhere.
- **Run 2 (fixed) stopped collapsing but was worse than SFT.** It added an NLL
  term on the chosen side (RPO-style), balanced the two kinds of decision pairs,
  and refused to push an adapter whose first-token call rate drifted too far.
  Teacher-forced at catalog 16: 1.5B 62.5% vs SFT 73.3%, 3B 72.6% vs SFT 78.5%,
  lower on reply steps, call steps and tool names alike. The anchor overcorrected
  toward calling (1.5B call rate 0.72 -> 0.91, 0.5B -> 1.00, teacher ~0.8), which
  made SFT's existing over-calling worse. 0.5B was not scored.
- **What replaced it.** GRPO with an execution-checked reward (Stage G) did what
  DPO was meant to: at 1.5B it beat SFT at every catalog (c16 73.4% -> 76.9%), and
  at every size it cut the over-calling (3B reply steps answered as replies 55.0%
  -> 78.9% at c16). So Stage I runs SFT and GRPO only, 5 seeds each.

The failed adapters stay on the Hub as evidence (`tool-router-<size>-dpo`,
`-dpo2`).

### Serving on a T4 (Stage F)

vLLM 0.30.0 on a single Kaggle T4 (fp16), replaying the recorded forced-eval prompts
(no API calls). Accuracy is teacher-forced over 142 episodes (905 tool-call steps,
511 reply steps), each config paired with its fp16 / unguided parent by episode
(`make report-f`, paired bootstrap 95% CI; * = the interval excludes 0). Latency is
`serve_bench.py`: 48 measured requests per concurrency level, 3 repeats, mean of
the repeats shown (`results/serve-bench-*.json`).

**Quantization (F4, GPTQ W4A16, group 128): fp16 -> GPTQ**

| Model | Catalog | Step agreement | Reply steps answered as replies |
|---|---:|---:|---:|
| Qwen2.5-0.5B + LoRA | 16 | 66.8% -> 54.9% (−11.9*) | 45.0% -> 49.1% (+4.1*) |
| Qwen2.5-0.5B + LoRA | 40 | 28.6% -> 16.2% (−12.4*) | 52.4% -> 63.2% (+10.8*) |
| Qwen2.5-0.5B + LoRA | 80 | 32.7% -> 18.2% (−14.5*) | 60.5% -> 70.5% (+10.0*) |
| Qwen2.5-1.5B + LoRA | 16 | 73.3% -> 68.8% (−4.4*) | 53.8% -> 55.4% (+1.6) |
| Qwen2.5-1.5B + LoRA | 40 | 54.4% -> 56.7% (+2.3*) | 59.3% -> 57.7% (−1.6) |
| Qwen2.5-1.5B + LoRA | 80 | 38.1% -> 29.1% (−9.1*) | 60.9% -> 59.7% (−1.2) |
| Qwen2.5-3B + LoRA | 16 | 78.5% -> 79.3% (+0.9) | 55.0% -> 45.8% (−9.2*) |
| Qwen2.5-3B + LoRA | 40 | 75.8% -> 76.1% (+0.3) | 58.1% -> 42.3% (−15.8*) |
| Qwen2.5-3B + LoRA | 80 | 57.5% -> 53.5% (−4.0*) | 62.8% -> 46.4% (−16.4*) |

GPTQ 3B keeps its tool calls but answers far more reply steps with a tool call.

**Guided decoding (F3, 3B):** step agreement is unchanged (c16 78.5% -> 78.5%,
c40 75.8% -> 76.0%, c80 57.5% -> 57.6%, all within ±0.7). The one change is
hallucinated tool names, which go to zero (c40 0.7% -> 0.0%*, c80 0.9% -> 0.0%*).
The step confidence stays about as useful: AUROC 0.797 guided vs 0.809 unguided
at c80 (`results/escalation-sim-*.json`). Both are overconfident between 0.4 and
0.7, guided slightly more (ECE 0.144 vs 0.127, `results/calibration-f3-qwen3b-c80.png`).

**Latency, 3B + LoRA unless noted: p50 seconds / requests per second at concurrency 1, 8, 32** (`make report-f`)

| Run | Catalog | c=1 | c=8 | c=32 | Errors / repeat |
|---|---:|---:|---:|---:|---:|
| Prefix caching on (F6) | 16 | 4.1 / 0.085 | 26.8 / 0.149 | 193 / 0.143 | 0.0 |
| Prefix caching on (F6) | 40 | 5.4 / 0.082 | 30.0 / 0.126 | 216 / 0.124 | 0.0 |
| Prefix caching on (F6) | 80 | 8.3 / 0.057 | 49.4 / 0.093 | 320 / 0.090 | 0.0 |
| Prefix caching off (F5) | 16 | 10.2 / 0.056 | 52.9 / 0.079 | 341 / 0.075 | 0.0 |
| Prefix caching off (F5) | 40 | 15.9 / 0.043 | 75.3 / 0.055 | 480 / 0.051 | 0.7 |
| Prefix caching off (F5) | 80 | 33.7 / 0.023 | 147 / 0.028 | 576 / 0.025 | 16.3 |
| 3 adapters loaded, one used (F2) | 16 | 4.1 / 0.085 | 26.6 / 0.149 | 190 / 0.146 | 0.0 |
| 3 adapters, round-robin (F2) | 16 | 4.7 / 0.085 | 35.8 / 0.126 | 221 / 0.115 | 0.0 |
| Guided (F3) | 16 | 4.1 / 0.090 | 25.0 / 0.154 | 177 / 0.153 | 0.0 |
| Guided (F3) | 80 | 8.2 / 0.057 | 45.5 / 0.095 | 312 / 0.092 | 0.0 |
| GPTQ, merged (F4) | 16 | 1.6 / 0.231 | 19.2 / 0.316 | 113 / 0.252 | 0.0 |
| 1.5B + LoRA, fp16 (F4, memory-matched) | 16 | 2.8 / 0.142 | 14.1 / 0.290 | 96.4 / 0.274 | 0.0 |

Errors (600 s client timeout, mean per repeat) appear only with prefix caching
off, at concurrency 32. The GPTQ speedup is mostly the 4-bit decode: about 2.3x
the tokens/s of fp16 3B at concurrency 1 (23 vs 10). Its offline replies at c16
also run ~21% shorter (91.7 vs 116.1 tokens mean), partly because it answers
fewer reply steps with text. GPU-seconds per request for the cost model:
`results/serving-cost-inputs.json` (no $/GPU-hour rate chosen yet).

**What goes forward:** guided decoding is the recommended serving setting, since it
costs no accuracy or latency and removes hallucinated tool names. GPTQ is not used:
it is faster, but losing 9–16 points on reply steps is the wrong trade for an agent
that runs whole conversations. Neither gets its own free-running cells: guided
decoding leaves step agreement unchanged, so it would spend quota to confirm a
near-zero difference.

## 2. The divergence plot

<!-- Per-step agreement on x, end-to-end task success on y, one line per catalog
     size, diagonal reference line. The figure people will screenshot.
     Regenerated by notebooks/plots.ipynb from results/*.jsonl — never hand-drawn. -->

## 3. Why the two numbers disagree

The 3B student agrees with the teacher on 78.5% of steps at catalog 16 and 57.5%
at catalog 80, yet completes 9.0% and 1.7% of tasks on its own. The two numbers
measure different things. Step agreement is teacher-forced: before every step the
conversation is reset to the teacher's own history, so a mistake costs exactly one
step and the next step starts clean. In a free-running episode nothing is reset.
The student's mistake stays in the context, the tool result it produced steers the
next step, and the simulated customer reacts to what the student actually said.
A task needs about 12 agent turns, and if each were an independent 78.5% coin the
whole episode would come out right about 5% of the time (0.785^12); at 57.5% per
step it is about 0.1%. The turns are not independent, but that arithmetic is
closer to the measured free-running numbers than the step agreement is.

The errors do not stay small, they compound. Of the 300 free-running 3B episodes at
catalog 80, 142 ended because tau2 stopped them after repeated failed tool calls,
and 110 of those 142 had called a distractor tool, one of the look-alike tools the
larger catalog adds. The pattern is the same each time: one early wrong decision,
then the model treats its own failed result as information, guesses instead of
asking, and repeats the guess. The over-calling seen in forced eval (3B SFT answers
only 55–63% of reply steps with a reply) is what starts it. When the right move is
to ask the customer a question, the student calls a tool instead, and from then on
it never hears the answer it needed.

**Worked example** (task 73, seed 0, catalog 80). The customer, Fatima Wilson,
wants to return everything from her last order except the coffee machine. The
teacher's step 2 is a reply: *"I need to authenticate your account... Could you
please provide your email?"* She gives it, and the teacher finds her account and
finishes the return (reward 1.0). The student's step 2 is a tool call to
`users_getPresence`, a distractor that does not exist in the retail environment
("Tool not found"). In forced eval that is one wrong step out of the episode's
dozen. Free-running, the student now has no user ID and has not asked for one. It
guesses an email (`fatima.wilson@example.com`, "User not found"), then a name and
zip (`12345`, then `60606`, then `90210`), then calls `find_user_id_by_name_zip`
with `90210` six more times. After ten failed tool calls tau2 ends the episode,
reward 0. The customer never spoke a second time.

## 4. Failure taxonomy

<!-- Stacked bar by model size over the five buckets (plan §3). Note which
     failure modes grow as the catalog grows. Buckets 1 and 4 have different
     fixes — constrained decoding vs more arg-focused training data. -->

## 5. The escalation curve

<!-- Cost vs task success, thresholds annotated. From the Stage D sweep. -->

The numbers are in the Stage D table in §1. The step confidence is a good per-step
signal (AUROC 0.811 at catalog 80: the steps it doubts really are the ones it gets
wrong), but the curve is close to a straight line from "student only" (1.7%, no
teacher calls) to "teacher only" (60.3%, 12.2 calls per episode). Escalating 39% of
turns buys 45% of the teacher's success; 86% of turns buys 90%. §3 explains why: one
missed error is enough to sink an episode, so the router has to catch almost all of
them, and at catalog 80 the student is unsure of most turns.

## 6. What I'd ship

For a multi-turn customer-service agent I would ship the frontier model and not
a small one, at any catalog size I measured. The best small model (3B + LoRA) on its
own completes 9–13% of tasks at catalog 16 (SFT 9.0%, GRPO 12.7%) and 1.7% at
catalog 80, against the teacher's 60.3%. Routing does not change the answer:
threshold 0.95 reaches 90% of the teacher's success but still sends 86% of turns to
the teacher, so the saving is small and the extra serving stack is not worth it.
Where I would use the 3B is single decisions with a short, fixed catalog, where it
is checked one step at a time: around 16 tools, guided decoding on (no
hallucinated names, no latency cost), GRPO adapter (fewer needless tool calls),
fp16 rather than GPTQ. Examples are picking which tool a request needs or whether
it needs one at all, with a person or the frontier model handling the
conversation. I would reach for the frontier model whenever the job is a whole
conversation, the catalog grows past a few dozen tools, or a wrong action is
expensive.

## 7. What I didn't measure

- **One domain, one benchmark.** Everything is tau2-bench retail: 60 eval tasks,
  English only. Other domains (airline, telecom) and other languages may behave
  differently, especially in how many look-alike tools a catalog contains.
- **One teacher, and a weak one.** Every student is distilled from Nemotron 3
  Ultra, which solves about half its tasks (Gate 1, §1). A stronger teacher would
  give better training data and a higher ceiling for routing; I did not test one.
- **A simulated customer and an LLM judge.** The customer is an LLM, not a person,
  and part of each reward is an LLM judging the agent's replies. Real customers are
  less cooperative and less predictable, so absolute success rates are probably
  optimistic; the ordering between models should hold better than the levels.
- **The simulator changed mid-project.** `nemotron-3-super-120b-a12b:free` lost its
  only provider on 2026-10-20. Everything from then on (the catalog-80 teacher
  re-run, Stage D, Stage I) uses `nemotron-3.5-super-vl:free` as customer and judge
  (`configs/sim/nemotron35.yaml`). Gemma 4 was tried first and was rate-limited on
  every call. Stage A and Stage B are the epoch-1 numbers. No number is compared
  across the two simulators; `eval_free` and `stats.py` refuse to mix them.
- **No dollar costs.** All API calls ran on free tiers, so the escalation curve
  counts teacher calls, not dollars. Serving cost is GPU-seconds per request on one
  T4 (`results/serving-cost-inputs.json`), with no price per GPU-hour chosen.
- **Not run:** a 7B student (Stage C, ~75–95 Kaggle GPU hours plus about a
  week of API quota), episode-level RL (Stage H), DPO in the free-running eval (stopped, §1),
  and free-running cells for GPTQ and guided decoding (judged from teacher-forced
  results only). Latency was measured on a Kaggle T4, not on production hardware,
  and not end to end with the API calls.
- **Labels checked, not written, by a person.** The 30 failures used to validate
  the failure classifier were drafted by a model and then checked by me (100%
  agreement with the classifier).

## 8. Reproduce it

```bash
make setup     # .venv + local deps
make check     # lint + tests
make smoke     # every script's --smoke path, well under two minutes
```

```bash
make eval      # every table above, recomputed from the episode logs (pulls them from the Hub)
```

`make eval` needs no GPU and no API key: it recomputes task success with 95% CIs across seeds
(teacher, Stage A, Stage D) and the forced-eval tables from the logs. Re-running the episodes
themselves is the Kaggle notebooks' job (`notebooks/kaggle_stage_a.ipynb`, `kaggle_stage_d.ipynb`).

The router, served (needs an NVIDIA GPU and the NVIDIA container toolkit):

```bash
HF_TOKEN=... OPENROUTER_API_KEY=... docker compose up    # vLLM student + router on :8080
curl -s localhost:8080/route -d '{"messages": [{"role": "user", "content": "Hi"}]}'
```

---

## Repository

```
src/prompts.py      the shared serializer — imported by train AND eval, never copied
src/config.py       experiment schema; catalog is an eval axis, never a train field
src/invariants.py   assertions that abort a run rather than produce plausible garbage
src/runlog.py       append-only JSONL with per-cell resume (sessions die at 12h)
configs/            one YAML per experiment cell, all extending base.yaml
results/            raw run JSON, never hand-edited
```

### Working rules

- Every script takes `--smoke`: same code path, tiny inputs, under two minutes.
- `make preflight` before any job over an hour.
- A stub refuses to run without `--smoke`, so it cannot be mistaken for a
  working pipeline.
- Changing `src/prompts.py` changes its hash and aborts every run until the pin
  in `configs/base.yaml` is updated. That is intentional: prompt-format drift
  between train and eval is the top-ranked silent failure in this project.
