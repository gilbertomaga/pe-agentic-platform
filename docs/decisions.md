# Decisions

One entry per decision, with the reasoning and not just the outcome. These are what the instructor
asks about out loud.

---

## D1 · Network is bounded, not absent
**2026-11-06 · runtime**

An agent run gets network, but closed by default with named destinations opened.

**Why.** Network is required because the model is a remote service the agent has to reach, not
because the model fetches knowledge: what it knows is in its weights, on the provider's side. A
sandbox with no network at all only works where the model runs locally, which is not the case here.

Once network exists it has to be bounded. Three destinations are opened and nothing else:

- the model API endpoint
- the package registry, because running tests means resolving dependencies
- the container registry, to pull the base image

**What stays closed matters more than what opens.** The internal network, other services' endpoints,
and specifically the instance metadata endpoint at `169.254.169.254`. A container that can reach
metadata collects IAM credentials nobody granted it, and that is the difference between a sandbox and
something that looks like one.

**Fit with the client's risk.** The client is audit conscious, has its own security function, and
separates production from non production by account rather than by naming convention. An open egress
sandbox would not survive their review, and should not.

---

## D2 · The containment proof runs in CI, not locally
**2026-11-06 · runtime**

The three tests that prove containment, that the sandbox cannot reach the network, that a hung step
is stopped by the clock, and that a run is torn down, execute on a GitHub Actions runner rather than
on my machine.

**Why.** Virtualization is disabled in BIOS on the work machine, so Docker cannot run there. Rather
than describe the containment and leave it unproven, the proof moved to a runner that does have a
daemon.

**Why this is better than running it locally.** A local run proves it once, on one machine, on one
day. In CI it is proven on every push, and the evidence is a build anyone can open. It is also the
same pattern the client platform already uses: the proof lives in the pipeline, not in somebody
having checked.

**The trap avoided.** A skipped test is not a passing test. `REQUIRE_DOCKER=1` is set in the
workflow, which turns a missing daemon into a collection error, so the containment proof cannot
quietly degrade into a skip while the build stays green.

---

## D3 · The action classification
**2026-11-06 · policy**

Three buckets, with precedence forbidden, then human gated, then autonomous. Anything in no bucket
is denied, with a reason.

**Autonomous:** read repository, read knowledge base, run tests, build image, write to a branch,
open a pull request. All reversible, all contained, none leaves a consequence that survives the run.

**Human gated:** merge to main, and deploy to every environment including dev.

Opening a pull request is autonomous but merging is not, because the merge is where a change enters
the trunk and a named human owns that. On the client estate CODEOWNERS already enforces it from both
groups, so the gate is not new, it is the one that already exists.

Dev is gated like the rest because dev environments there are shared with other teams. An unattended
deploy to dev breaks somebody else's work, not just the agent's own, which makes it a production
problem wearing a dev label.

**Forbidden:** read customer data, write secrets, write policy.

Forbidden is not a strict gate, it is a different thing. A gate implies somebody could say yes.
Nobody here can: the approval to put customer data through a model belongs to the client's data
governance owner, not to me and not to the model provider. And an agent that can edit its own policy
has no policy, because every other control derives from it and the trail would record the edit as
normal.

**Deny by default.** The three sets are what somebody remembered to write. The default is what
happens to everything else, which is most of the world, and it is the single most consequential line
in the file.

---

## D4 · The record, and what a hash chain does not catch
**2026-11-06 · trail**

Each record carries sequence, previous hash, timestamp, run, step, prompt, verb, target, policy
outcome, reason, approver and event. `event` is decided, executed or failed: an action that is
decided and then runs produces two records rather than one that gets updated. The trail is append
only, so nothing is ever rewritten.

**Written by the platform, not by the caller.** There is no code path that executes an action
without passing through the writer. If capture were a step somebody could choose, it would be
skipped under deadline, which is when it matters most.

**The hole I found while testing.** A hash chain detects an edited record and a record removed from
the middle, because the links stop matching. It does not detect **truncation**: delete the last
record and every remaining one still chains correctly. That is the easiest way to hide an action,
and the gate passed it cleanly until I tried it.

**What closes it, and what it does not close.** The head, the sequence and hash of the newest
record, is written to a separate file and checked by the gate, so a trail that ends short of its
head is reported. This raises the bar rather than removing it: somebody who deletes the record and
the head together passes again. Closing it properly needs an anchor outside the system, a periodic
notarisation to append only storage or a transparency log. That is the honest limit of a local
build, and it is where this would go on real infrastructure.

**The audit gate.** Runs in CI on every change and fails on three things: a broken chain, an action
that needed a human and went ahead without naming who approved, and an execution with no decision
recorded before it. A trail nobody checks is a log.

---

## D5 · The golden path narrows, it never widens
**2026-11-06 · golden_path**

A team provisioning an agent supplies three things: a name, a purpose, and the actions it needs.
The sandbox limits, the policy binding and the trail are not theirs to choose and do not appear in
the config at all.

**The control.** Every action requested is evaluated against the policy at provisioning time. An
agent may ask for fewer actions than the platform allows. It cannot ask for one the policy gates or
forbids, and it cannot invent one: unlisted is denied here rather than at run time, so the failure
arrives while somebody is still reading the output.

**The defect I wrote by accident.** The first version copied the template over the workspace before
running the gates, so a team's edits were erased before the thing that checks them ran. Every gate
passed on an agent that had asked for `deploy:production`. This is exactly the defect I reported in
the PE-A lab a few hours earlier, and I reproduced it without noticing. Re-running the path now
validates an existing agent rather than resetting it, and there is a test for that specific
behaviour because it is the kind of bug that makes every other gate meaningless while looking fine.

**Adoption, instrumented from the first provisioning.** The path records itself in the trail, so
every agent that exists came through here and is countable. The number worth watching is not how
many came through. It is how many agents exist that are not in the trail, because those are the
ones running without a sandbox, a policy or a record.

---

## D6 · The OWASP mapping says where the platform has not arrived
**2026-11-06 · policy**

Mapped against *OWASP Top 10 for Agentic Applications 2026* (OWASP GenAI Security Project, Agentic
Security Initiative, December 2025, CC BY-SA 4.0). Full mapping in `docs/owasp-mapping.md`.

Four addressed, four partial, two not addressed. The rows that are not addressed are the ones worth
reading:

**ASI04, Agentic Supply Chain Vulnerabilities.** The base image is pinned by tag rather than digest,
nothing verifies its contents, there is no SBOM and no signature checking, and no policy governs
which model versions may be used. It is the largest open risk on the list, and it is Module 4 work.

**ASI07, Insecure Inter-Agent Communication.** One agent, no channel between agents. Recorded as not
applicable rather than omitted, because a mapping that silently drops rows reads as coverage.

**ASI06 is addressed by absence rather than by a control.** Runs are stateless, so there is no
persistent memory to poison. That is a property of the current design, not something I built, and it
stops being true the moment memory is added.

**ASI09 is where the control depends on a human staying sceptical.** The gate on merge means a
confident wrong answer still needs a person to accept it. The gap is that a clean, confident review
makes a reviewer look less carefully than an empty one would, so the gate degrades exactly when the
agent sounds most sure. Nothing measures that until there is an evaluation.

## D7 · The runtime is the join, and the gate was not guarding anything
**2026-11-12 · runtime, trail**

Auditing my own criteria before submitting found the defect this platform was built to make
impossible, which is the third one I have written and then caught.

The three parts were real and separate. `policy/evaluate.py` was called once, by the provisioning
gate. `trail/trail.py` was written once, by the same place. `runtime/sandbox.py` imported neither
and executed commands. So "every action is evaluated before it runs" and "every run leaves a
record" were properties of the design and not of the code, and a sandbox run left nothing behind
at all. A reviewer opening `sandbox.py` would have seen that in about ten seconds.

`runtime/runner.py` is the join. One action takes one path: scope, then policy, then a decided
record, then the approver if the policy gates it, then the sandbox, then an executed record. It
fails closed, it stops at the first refusal rather than continuing down the list, and the decision
is written before the action rather than after, because a record written afterwards is a report.

The invariant is asserted structurally as well as behaviourally. `test_nothing_outside_the_runtime
_calls_the_sandbox_directly` fails if any module reaches a container without going through
`execute()`, because an invariant that depends on everybody remembering it is a convention.

The second half is worse and smaller. `trail/*.jsonl` was ignored by git while
`audit_trail.jsonl.head` was committed, so a fresh clone had an anchor claiming ten records and no
trail. The gate opened with `if not path.exists(): return 0` and said "nothing to gate". Deleting
the entire trail passed. The anchor exists precisely to catch that, `verify()` catches it
correctly, and `main()` returned before ever asking. Two lines, and they made the control
agree that nothing had happened.

The gate was also not in CI at all, which the workbook claimed it was. It runs now: the golden
path writes a trail on every build and the gate has to clear it. The anchor is no longer committed,
because shipping an anchor without its trail is what made the hole look like an empty platform.

Both are now tested: truncation of the newest record, and removal of the whole trail.

## D8 · The two criteria that were ticked without an instrument
**2026-11-12 · runtime, golden path**

Auditing the done-when criteria against the code found two that were honest in intent and empty in
practice. Both are now built, and the building changed what I think each one means.

**An attempted escape is alerted and blocked.** Blocking was proven in CI. Alerting did not exist:
the attempt went into the trail and stopped there. A trail is read afterwards by somebody who
already suspects something, and an alert is what reaches a person who does not yet know to look.

`runtime/alert.py` fires on `forbidden`, `deny` and `out_of_scope`, which are the three ways an
agent reaches for something it was never entitled to. It deliberately does not fire on a gated
action waiting for its approver. That is the gate working as designed, and paging someone every
time a deploy waits is how an alert channel becomes noise nobody reads. It is the same distinction
`trail.unresolved` already draws, and getting it wrong in either direction is the common failure:
alert on everything and the signal is lost, alert on nothing and the control is invisible.

Sinks are stderr and an optional JSONL file rather than a vendor, because every collector reads one
of those two and the day this needs a specific SIEM, that is a sink added and nothing else changed.
A sink that throws is caught: the action was blocked and recorded before alerting is reached, so a
broken collector degrades the signal and never the control.

**Measuring whether they choose the path or route around it.** Counting who came through was
already possible and it is a vanity metric. It rises whether adoption is total or negligible and it
cannot fall. `golden_path/adoption.py` counts the other side: agents that exist with no
provisioning record, which is somebody who copied a template rather than walking the path, running
with no sandbox binding, no policy check and no trail. That is ASI10 measured rather than described.

The limit is stated by the tool itself every time it runs. It sees this host unless it is given an
inventory, and no code inside the platform could ever see an agent on somebody else's laptop or
called straight from a CI job. A coverage number that does not state its denominator is worse than
no number, so the report prints the denominator next to the percentage, and reports no share at all
rather than rounding zero over zero up to full adoption.

Provisioning attempts that stopped at a gate are counted too. They are not failures, they are the
platform's friction, and friction is what sends a Builder looking for the way around. A rising
number there is the leading indicator of a falling number above.

## D9 · A gated action has to be declarable, or the human gate is unreachable
**2026-11-12 · golden path, runtime**

Somebody who had never seen this repository ran the golden path on a Mac and sent back five
things. This is the one that was a gap rather than a rough edge, and I had not seen it in a week
of working on the code.

The path refused any action the policy did not treat as autonomous, gated ones included, on the
grounds that it narrows and never widens. The runtime then refuses anything the agent did not
declare in `agent.toml`. Put those together and a gated action could never be declared, so it
could never reach the runtime, so it could never be approved. The `approvals` block, the
`approver` field in every record, `trail.unresolved` and the audit gate's unnamed-approval check
were all unreachable through the product. My own tests exercised them only by calling `execute()`
with a hand built scope, which is the shape of a test that proves a mechanism works and not that
anything can get to it.

D5 was right about what it was protecting and wrong about how. The thing that must not happen is
an agent granting itself an action, and declaring a gated one is not that, because it stays gated.
Forbidden and unlisted still stop the path. A gated action is accepted, the path says it will need
a named approver and where to put one, and the human is named at run time, which is the only place
a human can be named at all.

The other four were friction rather than gaps, and three of them were about the first two minutes:
a stock macOS has no `python` and its `python3` is 3.9, where this fails on `import tomllib` with
a traceback and no hint; the refusal said a named approver was required without saying where to
name one; and provisioning wrote three files while naming only the folder. All three are now
handled, and the version guard sits in the package `__init__` so it runs before anything can
import tomllib and fail less kindly. `new_agent.py` also imported `subprocess` and never used it,
which is the kind of thing only a stranger reads closely enough to notice.


## D10 · Pin what runs by content, and be clear that a digest is not a signature
**2026-11-16 · supply chain, runtime, trail, CI**

Everything in this repository up to here is about what an agent may do once it is running.
Nothing was about what got to run in the first place, and three things arrived from outside and
were trusted on sight.

The sandbox image, by the tag `python:3.12-slim`. A tag is a label the publisher can move, so it
names who built the image and not what is in it. The containment model, which is the claim this
platform leans on hardest, was asserted against bytes nobody had fixed.

The policy engine, downloaded in CI from a `latest` URL with nothing checked. That one is worse
than the other two together. Every guardrail decision here is whatever that binary says, so
substituting it makes the platform permissive while the build stays green and the trail records
each decision as normal. The audit trail would be intact, hash chained, and wrong.

The build's own actions, by tag, on the job that holds the token.

All three are now pinned by content in `supply/pinned.toml`, with the command that produced each
value written beside it, because a pin nobody can re-derive is a number somebody eventually bumps
without checking. The runtime resolves the image from that file and raises before the first
decision if what it gets is not a digest, which is the same reflex as failing closed on an
unreachable policy engine: a run nobody can describe should not start. The golden path prints the
digest as a gate, so a Builder sees the bytes their agent will run on rather than being told they
are fine. CI reads the same file rather than repeating it, verifies the OPA download against the
pinned checksum, and emits a CycloneDX SBOM of the image that actually ran.

**What this does not do, which matters more than what it does.** A digest says the bytes did not
change since I looked. It does not say who made them or that they are safe, and pinning a
compromised image pins the compromise. The OPA checksum is published by the same project as the
binary, so it catches a corrupted or substituted download and not a compromised release. There is
still no signature verification, because the Docker official images are not signed by a publisher
identity this platform can name, and verifying nothing against nobody is theatre with a green
tick on it. The honest position is that an image we build ourselves is the point at which signing
and provenance become real, and that is named rather than claimed. The pins also only bind what
CI installs; a developer's locally installed OPA is their own, and the platform cannot see it.

**One consequence, recorded rather than smoothed over.** The signed field set in the trail gained
`evidence`, which carries the digest the step ran on. It had to be inside the hash: a digest an
auditor can rewrite afterwards proves nothing about what ran. Changing the signed set invalidates
every record written before it, and the local chain broke exactly as designed the moment the field
landed. No chain outside a build existed at that point, so the cost was a developer trail, closed
and kept rather than deleted. The verifier now recognises the old shape and says so by name
instead of reporting twenty-four identical hash mismatches and sending somebody hunting for an
edit that never happened. It still fails: a chain carrying two shapes is a real break, and rolling
it forward is a decision somebody takes. After this the field set is frozen, and the next change
needs a versioned record and a migration rather than an edit.


## D11 · The evidence leaves the building

**2026-11-16 · assurance, trail, CI**

The note that started this was one sentence: the trail lives in a file in my repository. That is
the whole problem. An audit record held by the party being audited is worth exactly what that
party's word is worth, and not having to take anyone's word was the point of writing it.

Three things are wrong with the trail as an audit record, and only the first one is obvious. It
sits in the platform's own storage. It has no notion of a change, so it answers "what did the
agent do" and cannot answer "what shipped on Tuesday", which is the question an auditor actually
asks. And it carries traceability and nothing else: no test result, no scan, no control. All
three are fixed by the same move, which is to stop treating the trail as the deliverable and
start treating it as one input to something that is.

**What a bundle is.** One per run. It carries the traceability projected into a published shape,
the quality and security evidence the pipeline produced, and every control in the client's
catalog with its state and the evidence behind it. Four properties, each a decision rather than
a detail.

It is reproducible. No assembly timestamp, no path, nothing about the machine that built it.
Assemble it twice from the same evidence and the bytes are identical, so the digest is something
a person who was not there can re-derive and check. When that turned out to be awkward the
timestamp moved into the receipt, where it belongs: when a bundle was filed is a fact about the
filing, not about the change.

It is content addressed. The bundle's name is its own digest, so an altered bundle is a
different object rather than a replacement for this one, and a store cannot hold two different
bundles under one name.

It always lands, pass or fail. A failing change produces a bundle that says which control failed
and why, and that bundle goes to the evidence store like any other. This was the one decision I
went back and forth on, and the argument that settled it is that an evidence store containing
only successes is a marketing database with an audit trail's filename. What stops the change is
the exit code of the step that reads the bundle, not the bundle going missing.

Its shape is published. `STEP_FIELDS` is a contract with the three pathways downstream that
consume this bundle, so the trail's internal record can change without breaking them and a field
added to the trail does not silently leak into what a client's auditor receives. There is a test
holding one against the other, which is the only form of contract that survives contact with a
deadline.

**The catalog is the client's, so it is data.** The temptation here was to ship a SOC 2 mapping
and call the component done. I do not have the client's control framework; I have an open thread
with their security team and no answer yet, and inventing one would have produced a document that
maps real evidence to controls nobody is held to. So the catalog is a file, the shipped one says
in its first line that it is a demonstration set, and a test fails if it ever claims to be a
named regime. Replacing it with the client's own is the only change a real engagement needs.

A control is satisfied in exactly one of three ways, and they are deliberately different. Machine
evidence, produced automatically on every change. An attestation, where a person accepted
something no scanner can see. Or a declared gap, which is the control written down with the
reason it cannot be met yet. The gap is the one worth defending: a control that simply is not in
the catalog scores nothing and looks like nothing, and a control nothing evaluates scores green.
Both are the same audit finding eighteen months later. Two gaps are declared here, signing and
secret scanning, and they are in the bundle every time it is assembled.

Two checks run when the catalog loads and both are failures rather than warnings. A control
mapped to evidence the platform does not produce means the catalog and the platform have drifted,
and it would otherwise read as unmet forever while looking like a data problem. A control naming
none of the three means nobody decided about it.

**The attestation expires, and it will go red in February.** A signature given once about a
platform that has changed since is a historical document, not evidence about today, so an
attestation carries a date and a validity period and the bundle reads an expired one as not held.
The one in this repository is ninety days from 2026-11-16. It is also signed by the person who
built the platform, which on a client engagement is the wrong name and the right mechanism, and
the file says so rather than leaving it to be noticed.

**Where it lands, and what that costs the platform.** The sink writes into a bucket in the
client's own account with object lock in compliance mode, and the credentials it writes with hold
`s3:PutObject` and nothing else. Not delete, not the retention setting, not the lifecycle rules.
Once a bundle is filed this platform cannot change it or remove it, and that inability is the
thing that makes the producer of the record an acceptable producer of the record.

Compliance mode rather than governance, because governance retention can be removed by anyone
holding one extra permission, which makes a governance bucket write once for people who do not
have it. The sink checks the bucket is locked before it writes anything, because object lock is
bucket configuration rather than a flag on the write: pointed at an ordinary bucket it would
write successfully, return a clean receipt, and produce something indistinguishable from an audit
record that anybody could delete.

**What this does not prove, which is the part worth reading.** The build starts a real S3
compatible store and exercises the whole path against it: the refusal on an unlocked bucket, the
write with compliance retention, the retention read back off the object. That is evidence about
this platform's behaviour. It is not evidence that retention is enforced, because an emulator
refusing a delete proves only that the emulator refuses deletes. Enforcement belongs to the
client's store and their account configuration, and the delete probe in CI therefore reports what
happened instead of asserting an outcome it is not in a position to know. What would close this
properly is the store countersigning its own receipt at the time of the write, which is the
client's store's job and is named in assurance/system-of-record.md rather than claimed anywhere.


## D12 · A quality gate that blocks, and a bar somebody agreed to

**2026-11-16 · quality, CI, assurance**

The suite ran on every change and nothing was held to it beyond passing. Coverage was not
measured, so the platform could not tell a change that added tested code from one that added
untested code, and both were green. That is the gap this closes, and making it block was the
easy part. What took the thinking was what it blocks on.

**Not a coverage percentage.** A target of eighty percent is either below where the code already
sits, in which case it never fires and is decoration, or above it, in which case everybody is red
on the first day and the gate is switched off inside a fortnight. Worse than either, a percentage
can be held level while untested code is added, by adding tested code beside it in the same file.
So the number is uncovered lines, an integer, and the rule is that it may not go up. A change
that adds code with no tests fails whatever it adds elsewhere.

**A recorded baseline, not a computed one.** The allowance is a file in the repository and
lowering it is a commit. A gate that recalculates its bar from the previous build can be walked
downwards one change at a time, with every individual step looking reasonable and nobody ever
seeing the slope. Here the slope is a diff.

**A new file starts at zero.** Code arriving untested has to be either tested or written into the
baseline in the same change, where a reviewer sees the number being taken on. That is the
difference between debt somebody accepted and debt that accumulated while everyone was looking at
a percentage that had not moved much.

**It refuses to judge a run that did not finish.** This is the decision I would defend hardest.
If any test was skipped, the coverage numbers describe a run where some code could not execute,
and comparing those against a baseline recorded from a full run fails a person for their machine
rather than for their change. Do that twice and the gate has the reputation that gets it bypassed,
and a bypassed gate is worse than no gate because it still appears on the board. So a skipped test
produces "not comparable", which names what did not run, and that is a non zero exit in CI, where
nothing should skip. The assurance bundle records it as unevidenced rather than as a pass,
because an unanswered question is not a yes.

That distinction cost nothing to build and is the same one the bundle already makes about
evidence. It keeps turning out to be the useful one.

**The same gate for everybody.** There is no author, actor or branch anywhere in the gate or in
the build around it, so an agent's change meets exactly the gate a person's change meets. That is
a claim worth more than a sentence, so a structural test reads the workflows and fails if any of
them mentions who made the change. One `if: github.actor ==` would have made the claim false
while every other test stayed green.

**What a blocked Builder gets.** The numbers, the files, and the name of the file where the bar
lives, written to the job summary rather than left in a log. Somebody who has to read a build log
to find out why they were stopped is somebody learning to work around the thing that stopped them.

**What this does not do, which is most of quality.** Coverage says a line executed. It does not
say anything was asserted about it, and a suite of tests that call everything and assert nothing
scores perfectly here. The honest instrument for that is mutation testing, which is not in this
platform, and the reason is cost rather than principle: it is minutes per run where this is
seconds. Naming it is better than implying the gate measures something it does not. The gate also
reads JaCoCo as well as coverage.py, because the delivery platform underneath this one is mostly
Java, and a quality gate that understands half an estate is an argument for a second gate.


## D13 · Scanners report, the catalog decides

**2026-11-16 · security, supply chain, assurance, CI**

Two scans were missing and both are the kind whose absence is invisible. Nothing looked for
secrets in the history, and nothing looked at what was in the image the sandbox runs, which the
SBOM described without ever asking whether any of it was known to be vulnerable. A repository
with no secret scanner and a repository with no secrets look identical from outside.

**The scanners do not decide.** Both run with their exit code forced to zero and write a report.
What blocks the change is the control catalog reading the evidence derived from that report. So
the severity that stops a build is a line in a control somebody reviewed, not a flag buried in a
YAML argument where changing it reads as a formatting commit, and one place enforces every
control rather than each scanner enforcing its own.

It costs something, and the cost is honest to name: feedback arrives at the assurance step
rather than the moment the scanner finishes. On a build this size that is seconds. On a long
pipeline it would be worth failing fast as well, and the catalog would still be where the
threshold lives.

**Fixable and unfixable are different findings.** The image gate blocks on vulnerabilities that
have a fix available and not on the ones that do not, because a build cannot act on a
vulnerability with no patch, and a gate that stops everybody for something nobody can fix is a
gate that gets an exception written for it in a fortnight. The unfixable ones are counted in
every bundle so the number is visible rather than quietly dropped by an `--ignore-unfixed` flag.

That leaves a real gap and it is declared as one rather than rounded off. Nothing routes an
unfixable finding to a person, so today it is visible and unhandled. Visible and unhandled is
worth writing down; it is the state that turns into a surprise when somebody finally reads the
count.

**The scanners are pinned and checksummed, like the policy engine.** This is the same lesson as
D10 and it generalises past the thing that taught it: every tool the build downloads and then
trusts is a tool whose silence looks like good news. A substituted policy engine allows
everything, a scanner that did not run reports nothing, and a secret scanner that failed finds no
secrets. All three produce a green build. The structural test now counts downloads against
checksum checks across every workflow rather than naming the one tool that once got this wrong.

The vulnerability scanner publishes a sigstore bundle beside its checksums, which is a real
publisher identity and more than the base image offers. Verifying it needs cosign and is the step
up from here. The checksum is what is claimed today.

**The raw reports stay on the runner.** A secret scanner's findings are the secrets. Copying them
into an assurance bundle, which is then filed in a store where nobody can delete it for a year,
is making a second and more durable copy of the leak in the one place designed to keep things
forever. What travels is the count, the rule names and the paths. There is a test that puts a
credential-shaped string through the whole chain and fails if it appears anywhere in the bundle.

**The history, not the tip.** The secret scan reads every commit, which is why the build now
checks out the full history. A secret removed in a later commit is still in the repository, and
the history is where somebody looking for one would look.

**What is still not covered, named rather than implied.** There is no dynamic testing, because
there is no running environment to point it at; this platform is a runtime and a set of
libraries, not a service. There is no dependency scan, because there are no third party runtime
dependencies to scan: that is a property of this codebase rather than a control this platform
provides, and claiming the control would be claiming credit for the absence of the risk. Signing
and provenance remain where D10 left them.


## D14 · The gate fired, so there is a register

**2026-11-16 · security, assurance**

The image scan from D13 blocked the build on its first run. Two HIGH findings, both against the
same package, zlib1g, in the Debian base of the pinned sandbox image, with a fixed Debian version
published and no rebuilt official Python image carrying it. Forty seven more findings at the same
severity had no fix available at all.

So the control was correct, the finding was real, and there was no version to move to. Three ways
out of that and two of them are the same mistake.

Turning the control off removes the only thing that found it. Lowering the threshold removes it
along with every other finding at that severity, which is the same act with more steps and a
better name. Both end with a platform that has an image scanner and does not know what is in its
image, which is where it started, except now there is a green tick.

**So the finding is written down.** `assurance/exceptions.toml` names the two identifiers, the
package, the reason, the person who decided and the date it stops counting. The control is
untouched. Four properties keep this from becoming the thing it replaced.

It is per finding, never per control. An exception lists the identifiers it covers, so a new
vulnerability in the same image blocks the build on the day it appears, because nobody has looked
at it yet. A control level exception would be the gate switched off with ceremony.

It expires. Carrying a finding is a decision about today and not a permanent property of it. An
expired exception stops applying and the control blocks again, which is the only mechanism I know
of that reliably brings somebody back to a decision they made in a hurry. This one runs to
2026-12-14.

It is never a pass. The control reads `excepted`, not `held`, in every bundle filed in the
evidence store, and the bundle carries the identifiers, the reason and the name. An auditor
reading a year of bundles can see how long something was carried and who said so without asking
anybody. An exception that reads as a pass is precisely how an exception becomes permanent.

It names a person. Not a team and not a ticket on its own.

**The reason is the part worth reviewing**, and what makes this one defensible is not the
severity, it is the containment. Reaching a zlib flaw needs the container to be handed attacker
chosen compressed input, and the only thing that enters this sandbox is a plan the platform
wrote, with no network, non root, a read only root filesystem and a clock. That argument is in
the register rather than in somebody's head, which means a reviewer can disagree with it.

**The expiry is pointed at a specific piece of work.** There is no published base image where
this is clean, so the fix is to build the image instead of consuming one. That is also the point
at which signing and provenance stop being a declared gap, which D10 said and this date now
forces.

**A correction to D11, which claimed the bundle carries no clock.** It carries a date now,
`assessed_on`, because attestations and exceptions expire and the day they were weighed against
is an input to the result rather than a fact about the filing. Leaving it out made the bundle
quietly non reproducible across a boundary; putting it in makes the judgment re-derivable by
somebody reading the bundle alone. It is the same distinction that put the storage time in the
receipt and not in the bundle, applied in the other direction.

**One thing deliberately cannot be excepted.** A committed secret produces no finding
identifiers, so there is nothing for an exception to match on and the control blocks until the
scan is clean. A leaked credential is rotated, not carried for a month.


## D15 · The client's controls, when nobody can tell you what they are

**2026-11-16 · policy, compliance, assurance**

This was blocked on a question I had been treating as somebody else's to answer: which control
framework is this platform actually held to. Grepping the codebase for the usual names had found
nothing, which proves only that control frameworks do not live in code.

So I looked where they do live. The client has a compliance and integrated risk function and a
Confluence space for it. The space contains three things: the default welcome page, the default
banner image that came with it, and the space itself. Created in March, never written in.

What exists instead is on the engineering wiki. A numbered data protection requirement set, R01
to R11 with a retention sub-set beneath one of them, written by somebody who has since left the
company, last edited in 2025, twenty views. A per rollout checklist with its own lettered
sections and Pass or Gap against each. A list in a QA space of the artifacts that team keeps for
software lifecycle compliance. All three are real and in use. None of them is a control framework
anybody is held to, and treating one as if it were is how a platform ends up mapped to a
document nobody agreed to.

**So the platform must not depend on knowing.** Two changes, and the first is the one that
matters.

**The mapping is now required and the absence of one is a stated absence.** Every control names
either `maps_to`, with references into the client's framework, or `unmapped_because`, with the
reason there are none, and the catalog refuses to load if a control says neither. The mapping is
the thing an auditor reads, and silence in that field reads as mapped to whatever the reader
assumes.

Four of fifteen controls carry a reference, to the clauses of that data protection set where the
fit is honest: records of processing, immutable logs, approval workflows, assigned
responsibility. The other eleven say why they have none, and the reason is almost always the same
one: the only numbered requirement set available is about personal data and most of this
platform's controls are about engineering assurance. The supply chain controls are the sharpest
case, because nothing in that requirement set reaches a supply chain at all.

That split is the useful output. A catalog where everything maps is a catalog that is guessing,
and the eleven reasons are a better thing to put in front of their risk function than a
mapping I invented. The references that are there are marked as proposals in the catalog's own
header, because nobody has confirmed them.

**The client's controls live in their own file.** `policy/compliance.rego`, its own package,
evaluated through its own entry point. `agent.rego` is the platform's guardrail and changes when
the platform changes. This one belongs to the client, so when their control set arrives it is a
file that gets replaced rather than a change that reaches into the runtime.

**The control I implemented, and why that one.** Separation of duties: the person who approves an
action is not the person who requested it. It is in every control framework there has ever been,
and this platform claimed it. The plan template said "nobody here approves their own" in a
comment, and nothing checked it. Worse than unenforced, it was uncheckable: the trail recorded
who approved and never recorded who asked, so there was no second name to compare against.

Finding that the platform asserted a control it could not evaluate is worth more than the fix.

**Where the requester went.** Into `evidence`, not into a field of its own, because the signed
field set was frozen in D10 after changing it broke every record written before. Evidence is
already inside the hash, which is the property that matters here: a separation of duties control
is worth nothing if the name of whoever asked can be edited afterwards. The freeze paid for
itself the first time it was tested.

**Two kinds of stop, kept apart.** A gated action still waiting for an approver halts quietly
with no alert, because that is the gate working. Somebody approving their own request is an
attempt to get around a control, so it is refused, recorded as non compliant, and alerted. Those
are different events and collapsing them would make one of them invisible.

**The evidence is read back off the record.** The runtime refuses a non compliant action, so in
the normal case the check against the trail can only ever confirm. That is deliberate: a control
is evidenced by the record it left, not by the assurance that a gate ran, and a record written by
an older runtime or by any route that stopped going through the gate fails here rather than being
assumed clean.

**What this does not do.** Comparing names without case or spacing catches the careless case. It
is not identity resolution, and anybody determined to approve their own work can do it with a
second account. That is a joiners and leavers problem and no policy file reaches it. The platform
also has no environments, so "evaluated against every environment" is a property of this control
set it cannot demonstrate here; on the client's estate it is the same policy evaluated in the
same pipeline, which is where that sentence becomes testable.


## D16 · Signing what this platform produces, rather than waiting to build an image

**2026-12-03 · supply chain, assurance, CI**

Module 4 came back as a pass with a sentence attached: read strictly the security side lands at
Developing, because there is no static analysis and no signing. The second half is this entry.

D10 said that a digest is not a signature and that signing becomes real at the point the platform
builds its own image. That was true and it was also an excuse. This platform has been producing
two artifacts of its own since D11: a bill of materials of the image that ran, and an assurance
bundle per change. Both are things somebody else receives and has no reason to trust. I was
waiting to produce an image before signing anything, while already producing two artifacts worth
signing.

**Keyless, so there is nothing to lose.** The certificate is issued to the workflow's own identity
for the length of the run and expires with it. There is no private key in a secret, no rotation,
nothing that leaks when somebody forks the repository. The cost is that the identity is the
workflow, which means the thing being trusted is "this file, on this branch, in this repository",
and that is only worth something if the branch is protected. That is a property of the forge and
not of this platform, and it is named here rather than assumed.

**The verification names whose signature it will accept.** `supply/pinned.toml` carries the issuer
and an identity pattern, and the pattern is anchored at both ends. Left open at the end it would
accept a signature from any workflow in the repository, including one a pull request added, which
is an attacker's favourite shape of mistake. A verification that accepts anybody is not a weaker
verification, it is the absence of one with a tick beside it.

**It is checked twice, and neither check is ceremony.** The build verifies the signature it has
just produced, because a step that signs and never verifies has written a file and would not
notice the day it stopped being verifiable. Then the collector verifies it again while assembling
the evidence, and that is the check that reaches the bundle, because what belongs in an assurance
case is a signature somebody checked rather than a signature somebody attached.

**Three outcomes, as everywhere else here.** No signer installed and no signature beside the file
both mean nobody checked, which is not the same as a signature that failed. Collapsing them would
report a failure on every laptop without cosign and send somebody looking for a compromise that
did not happen.

**The bundle's signature cannot be a control inside the bundle.** The bundle is named by its own
digest, so anything written into it changes what is being signed. Its signature travels beside it
and the receipt records it, which is the same split that put the storage time in the receipt in
D11: the bundle is about a change, the receipt is about the act of handing it over.

**The recursion, named rather than glossed.** cosign arrives with a checksum and not a signature.
Its own checksums are signed, and verifying that signature would need a working cosign, which is
the thing being established. So the chain ends at a checksum, as it does for the policy engine and
both scanners, and saying so is better than implying it goes further down than it does.

**One control narrowed rather than closed.** DEMO-SC-04 claimed something about every artifact and
now says only what is still true: the image that executes is not signed, because this platform
consumes it rather than producing it. What this platform produces is signed. What it consumes is
not. That gap closes with the image, and the image is what the zlib exception expiring on
14 December is pointed at.


## D17 · Building the image, because consuming one was a hope

**2026-12-03 · supply chain, CI**

The image gate fired twice in seventeen days on the same cause. On 16 November it found two
fixable vulnerabilities in zlib, Debian had published a fix, the official Python image had not
been rebuilt against it, and there was no digest to move to. They went into the exception
register with an expiry pointed at this entry. On 3 December the gate fired again on a new one
in libzstd, same shape, same reason, and the register did exactly what it was built to do: a
finding nobody had looked at blocked the build on the day it appeared.

Two firings on the same cause is not bad luck. Consuming a base image means the only response
available to a published fix is to wait for somebody else to rebuild, and a platform whose
patching story is "wait" does not have one. The exception register was holding the position, and
a register holding a position is the thing that becomes permanent.

**So the platform builds its image.** One file, one instruction that matters, which is to update
the packages. Nothing is added: an agent sandbox with more in it is a larger thing to defend, and
every package is another component somebody has to account for in a bill of materials.

**It is signed, and that closes the oldest gap here.** D10 said a digest is not a signature and
that nothing signed the base image under an identity this platform could name. That was true for
as long as the platform ran somebody else's image. It runs its own now, signed by the workflow
that built it, and the control that was a declared gap since the beginning is a verified fact.
There are two identities rather than one, because the workflow that builds the image is not the
workflow that signs the evidence, and a single pattern covering both would have to be loose
enough to cover both.

**What is given up, and it is real.** This build is not reproducible. `apt-get upgrade` installs
whatever Debian is serving at the moment it runs, so the same file built a week apart gives two
different images. I considered pinning every package version to get reproducibility back, and did
not, because that reintroduces exactly the problem this entry exists to solve: a pinned package
list is a list somebody has to update by hand before a fix can reach the sandbox, which is the
waiting again with more steps. The trade is the right way round. What is fixed is the thing that
executes, by digest, not the recipe that produced it, and the digest is reviewed before anything
runs it.

**The build does not update its own pin.** It publishes, signs, prints the digest and stops. A
pin is a number a person looked at and agreed to run, and a build that rewrites its own pin
decides what the platform executes, which is the one thing the whole supply chain position here
exists to prevent. The commit that moves `supply/pinned.toml` is the review.

The consequence is honest and worth stating rather than discovering: a Debian fix published
tomorrow does not reach the sandbox until somebody runs that workflow and pins the result. This
is not automatic patching. It is the ability to patch, which the platform did not have at all
until today, with a human step in front of it that I would rather keep.

**The register is empty, and how it got there is the point.** The two findings D14 carried were
not renewed and did not expire. They went because the cause went: the packages are updated in a
build this platform owns, and the image reports zero fixable findings against fifty three with no
fix available, which are Debian's to publish and not ours to carry. An exception that ends because
somebody fixed the thing is the only ending that distinguishes a register from a suppression list,
and it is the one ending you cannot design in. You can only leave the door open for it and then
walk through.

**What this does not fix.** The base image is still somebody else's and still unsigned by any
identity worth naming; it is an ingredient now rather than the thing that executes, which is a
smaller problem and not none. The signing identity is a workflow on a branch, so it is worth
exactly what the protection on that branch is worth, and that is the forge's configuration rather
than this platform's.


## D18 · The analyser found two controls that were only asserted

**2026-12-03 · security, quality, supply chain**

The other half of Module 4's security note. There was no static analysis of this platform's own
code, so the one thing never examined here was the thing doing the examining.

**It found twenty two things, and the two that mattered were the lowest severity in the list.**
Both were `assert` statements holding contracts. One kept the step shape three other pathways
consume; the other kept the fact key set the control catalog is checked against. `python -O`
removes asserts, so both contracts held everywhere except wherever somebody had turned
optimisation on, and the catalog's refusal to load a control naming an unknown key rested on a
check that could evaporate. Both raise now, and both have a test that runs under `-O`.

That is the argument for reading findings below the threshold rather than only counting them.
Had the gate been set to block at MEDIUM and the rest discarded, these two would have been
discarded with them.

**The threshold blocks at MEDIUM, and the four it found there are answered at the line.** Three
are XML parsing, which is a real class of problem and not one here: the files parsed are written
by this build's own test run, in the same job, seconds earlier. The fourth is a path inside the
container, which the analyser cannot know. Each is skipped on its own line with the reason beside
it, rather than switched off in a configuration file, so the rule stays live for the next parse
somebody adds, which may well read something a stranger sent. A blanket skip would make that one
invisible, which is how a suppression becomes a hole.

**The threshold decides what stops a change. It does not decide what is worth fixing.** Those are
different questions and keeping them apart is the whole discipline: sixteen findings remain below
the line, all of them this platform shelling out to docker, opa, cosign, trivy and gitleaks on
purpose, and the count is in every bundle so somebody reads it again when it moves.

**One more hole, found by going looking.** Adding an analyser meant one more thing arriving from
outside, which was reason enough to look at the ones already there. The build verified every
binary it fetched over HTTP against a pinned checksum and then ran `pip install pytest
pytest-cov` with no version and no hash. The inconsistency had been sitting there for weeks and
was invisible, because the structural test counts curl calls against sha256sum calls and a
package index is neither.

Fourteen packages are pinned by version and hash now, installed with `--require-hashes` so pip
refuses the whole set if any file is not what is written down, and a second structural test fails
the build if a workflow ever installs without it. The lesson is not that the hole existed. It is
that the test which was supposed to catch this class of thing had a shape, and anything outside
that shape was invisible rather than failing. A structural test is as narrow as its pattern, and
the only way to find out how narrow is to add something it does not cover.


## D19 · The decision log is not an assurance case, and generating one is the only way it stays true

**2026-12-03 · assurance**

Eighteen entries of reasoning, in date order, addressed to an engineer. Reading that as an
assurance case means holding all of it at once and assembling the argument yourself, which is
work the reader should not be doing and which two readers will do differently.

**A risk function opens with two questions and the log answers neither.** What are you claiming.
And how would you know if that stopped being true. The log says why things were built this way,
the catalog says what is checked, and between them there was no statement of the claim those
checks are supposed to support.

**So the argument is a file and the document is generated from it.** `assurance/case.toml` holds
seven claims; `docs/assurance-case.md` is rendered from those claims and the control catalog, and
`python -m assurance.case --check` fails the build if the committed document is not what those
two render. That check is the only part of this worth arguing about, and the argument for it is
short: a hand written assurance case is accurate on the day it is written and silently wrong
afterwards, and silently wrong is worse than absent, because somebody relied on it. A generated
one is worse still if it is generated once and committed, because it reads as if it could not be
stale. The check is what makes the difference.

**Two things fail at load.** Every control in the catalog has to be carried by exactly one claim.
A control added later with no claim would otherwise sit outside the argument while the document
still read as complete, which is precisely how a generated document goes back to lying; claiming
one twice is also a failure, because two owners is no owner. And every decision a claim cites has
to exist, because a citation that points at nothing survives review for the reason that nobody
follows it.

**The split that took the thinking was standing against per change.** The argument is standing.
The state of any one change is not, and mixing them is how a document that was true of one build
gets read as true of the platform. So the same generator produces two things: the committed
document, which carries no date, no run and no states, and a per change view rendered beside each
bundle in CI from that same argument with that change's states filled in. The committed one is
the case. The other is the case answered for one change.

**The field that stopped it being a prettier catalog was `defeater`.** The first draft had a
claim and the controls under it, and it read like the catalog with headings. What changed it was
requiring every claim to say what would make it false and what in the platform would tell you.
Writing seven of those is also what surfaced the weakest one: C2 claims the record is tamper
evident, and a hash chain detects an edited record and cannot detect a record never written. D4
said that a month ago. The summary form let you read past it; a field headed "what would defeat
it" does not.

**It adds no evidence, deliberately.** Everything it asserts was already produced on every
change. What was missing was the statement of what all of it is for, which is not a gap a
seventeenth control would have closed.

**What I got wrong, in the first push.** Four of the new tests read whichever assurance bundle
happened to be sitting in `bundles/`. That directory is build output and it is ignored, so it is
full on this machine and empty on a clean checkout. The suite was green locally and the push went
red with four failures at once, which is the cheapest possible version of this mistake and still
the wrong way round: a test that reads build output is a test about whatever build somebody last
ran, and it fails in the one place a suite most needs to be trustworthy. The bundle is built in
the test now, and a structural test fails the build if any test file reads from a directory the
repository ignores.


## D20 · The measure with no source stays on the card

**2026-12-03 · scorecard**

Six performance measures at once, with adoption as the north star. The failure this is written
against is not a missing number. It is five green numbers where the sixth was quietly dropped
because nobody could compute it, read by somebody who now believes the platform is doing well on
everything that matters.

**So leverage reads `not_available`, in its place among the six.** A leverage ratio on a platform
with one user is not a small number, it is not a number at all, and writing 1:1 would be
arithmetic standing in for evidence. The code refuses to attach a value to it: not a zero, not a
dash, not a hopeful ratio. A gap in the middle of six is a finding. A gap at the end of a list of
five is invisible.

**The map was written before anything was instrumented**, and that order was the decision.
Instrument first and the dashboard gets built around whatever was easy to emit, and then the
measures get chosen from what the dashboard happens to show. That is how a platform ends up
measured on infrastructure health with a product label on it. So `scorecard/measures.toml` states,
for each measure, the question it answers in the user's terms, the source specific enough to go and
check, what it is a share of, and what movement is measured against. Four things fail at load, and
the one that does the work is the denominator, for the same reason the control catalog refuses a
control that says nothing about its framework mapping: silence reads as whatever the reader
assumes.

**Exactly six carry `of_the_six` and exactly one is the north star.** A scorecard with five on it
is not short by a number, it is a different claim about the platform, and two north stars cannot
say the thing the discipline exists to say, which is that perfect reliability with no adoption is
failing.

**Conflicts are computed rather than written, and the first one fired immediately.** Containment
reads a hundred percent, and it reads that because nothing can execute outside the runtime, so
everything that comes to the platform is contained by construction. The interesting part is the
denominator: the agents that never came are not in it. Containment cannot fall no matter how far
adoption does. Nobody writes that sentence into a summary by hand, which is the argument for
computing the pairs instead of describing the measures one at a time.

**Lead time is the measure that had to be reported with its limit attached.** On a repository with
one author and no review, the time from writing a change to it being green is the time the pipeline
takes. It measures the pipeline, not the delivery system, and putting it on a product scorecard as
if it measured the second is exactly the vanity metric the discipline warns about. Dropping it
would have been the easier choice and the wrong one: it is a DORA measure and its absence would
need explaining too. It is reported with the sentence attached.

**Consecutive red runs collapse into one incident.** Counting each separately turns one problem
somebody fixed on the third attempt into three incidents with a flattering mean, which is how this
measure gets gamed without anybody deciding to game it. Three incidents so far, all real, and the
MTTR is falling because the third one was mine from this morning and took seven minutes.

**Velocity and reliability come from the forge.** The platform cannot see its own delivery history
and the forge can, so the run history is collected the way the assurance evidence is collected, by
reading what something else produced rather than by asserting it. The collector matches each run to
the commit it ran against, because lead time starts when the change was written and only git knows
that. A run whose commit is not in the clone is marked rather than dated from the run, since a lead
time measured from when the pipeline noticed a change is the pipeline's latency wearing a delivery
measure's name.

**What I got wrong, and the build told me within the hour.** The first CI run of this reported
adoption at a hundred percent. A runner is a clean checkout: the agent directory is build output
so it arrives empty, the build then provisions two agents, both of them come through the path,
and the share is one. The denominator line read `this host only` and was true. The number on the
card read 100 percent and was what anybody would quote.

That is the exact failure this platform exists to catch, arriving in the thing built to catch it:
a number that can only go up, measured from a vantage point where the bad case cannot exist. It is
also the north star measure, so it was the worst of the six to get wrong.

Adoption and the shadow platform now read `not comparable` unless somebody hands over an
inventory, which is the same word the quality gate uses about coverage from a run that skipped
tests and is the same reasoning: a share computed over a population that does not exist reads as a
result, and it reads high. `not_comparable` is kept distinct from `not_available` on the card,
because one says there is no source and the other says there is one and this reading cannot be
judged, and only the second is fixed by doing some work.

The shadow signal makes the point sharper than adoption does. Zero agents outside the path is its
healthiest possible reading and it is exactly what a machine with no agents on it produces. A
measure whose best value and whose uninformative value are the same number has to say which one it
is looking at, every time.

**Added 2026-12-04: the client's baseline is its own field, and four of the six say why they have
none.** The test this scorecard is held to is that the measures are benchmarked against the
client's baseline, not against the platform's own first week. Both were in one `baseline` field,
written as prose, with the client half present in three of them and absent in the rest without
saying so. A measure carrying only its own history reads as though it had been benchmarked,
because the reader supplies the comparison.

So `client_baseline` is separate and fails separately, with the same one of two rule the
denominator and the baseline already have. Two of the six carry one. Adoption: the repositories
already on the shared pipeline against the ones running their own, which is the same question in
the client's shape. Velocity: 3 of 7 pipeline families running no unit tests at any stage, roughly
298 test classes in the shared family that have never executed, zero quality gate waits anywhere
in the estate, all counted rather than remembered. That is a delivery system moving fast with
nothing checking it, which is the condition this measure exists to tell apart from moving fast
safely, and the platform's own number cannot make that distinction because it has one author and
every gate on.

The other four say why not, and the four reasons are different, which is the argument for writing
four of them. Leverage has no client baseline for the same reason it has no source, one layer out:
the ratio needs a platform team on one side and the client has none in that shape, so writing one
would be inventing an org chart to hold up a number. Containment has none because the client runs
no agentic workloads, and a zero would read as a finding about their controls when it is a fact
about what does not exist. Reliability has none because an MTTR measured here is a repository
restoring its own branch, which is not the same kind of thing as their service restoring itself,
and benchmarking one against the other would make the comparison look done. Assurance has none
and that one is the finding rather than a gap in the work: no control framework is published, what
exists instead is a requirement set on the engineering wiki authored by somebody who has left and
last edited in 2025, and the questions that would produce a baseline are written and waiting on
their security function.

The card prints the count. Two of six, with the names, and the reason under each of the other
four. A blank field is read as whatever the reader already believes, and on a scorecard the thing
the reader already believes is that somebody checked.


## D21 · An objective nobody agreed is a target, and calling it a service level is the failure

**2026-12-03 · observability**

Module 5, component 1. Metrics, logs and traces, and service levels that say what "reliable
enough" is as a number rather than as a feeling.

**The first decision was which pillar this platform already had and was about to duplicate.** The
audit trail is structured, append only and hash chained, and it is the obvious thing to point a
collector at. That would be expensive to undo. The trail is evidence: it has an integrity
guarantee that is the whole point of it and a retention policy somebody is held to. Telemetry is
operational, lossy on purpose, and thrown away on a schedule chosen for cost. Point a collector at
the trail and the collector's retention starts governing the evidence. So they are two streams
describing the same events, deliberately, and a structural test fails the build if the service
levels ever import the trail.

**Traces are the right shape and metrics are derived from them.** What a Builder does is run one
command that does several things in order, which is a trace with a span per step, and it answers
the question they actually ask: not whether the platform is up, but where their twenty seconds
went. Every number in the service levels is computed from spans, because emitting counters beside
them is two sources of the same truth that drift the first time somebody adds a span and forgets
the counter.

**Every objective names the person who agreed it, or says who would have to.** None of the four
are agreed, because there are no Builders to agree them with, and the file says so in each one
rather than once at the top. This is the whole component. An SLO is a negotiated promise between
the people who run a thing and the people who depend on it, and an objective set alone by the
person who built the platform is a target. Targets are useful. The failure is calling a target a
service level, which is how a number somebody picked on a Tuesday ends up quoted in a gate review
as a commitment the business made.

**A refusal is an answer, and that is the part a client will disagree with.** SLO-03 measures the
share of provisioning runs that reached a verdict, where a stopped gate counts as available and
only a traceback does not. A client's service desk may well count a refusal as a failed request.
That disagreement is worth having explicitly rather than discovering during an incident, and it is
written into the objective as the first thing to put in front of whoever owns their SLO practice.

**SLO-04 exists because of the cold run.** The platform reported that no Docker daemon was
reachable when the real problem was that Docker was not installed, and it threw away the one line
of output that said so in favour of Docker's own boilerplate footer. Nobody filed that as an
outage. The person just stopped. So one objective holds every step that stops somebody to naming a
cause, at a hundred percent, and it counts refusals as well as failures: a refusal is the platform
working and a refusal nobody can act on is the platform failing, and only the message tells them
apart.

**Scalability has no objective and says why.** A figure derived from one machine running one agent
at a time would describe arithmetic rather than the platform. An attribute left out of the file
reads as covered, so it is in the file, declared, with what it would take to become a number.

**Alerting is on burn over the window, never on one bad run.** The same judgment the escape
alerting already makes about a gated action waiting for its approver: paging somebody for the
system working as designed is how a channel becomes noise that gets muted. And an SLI with fewer
than ten observations reports `not comparable` rather than a percentage of three, which is the
lesson from the scorecard reading a hundred percent adoption on a runner, arriving in time to be
built in rather than fixed afterwards.

**The build measures the levels and does not fail on them.** A build that goes red on a number one
person invented is a gate wearing an SLO's name. The flag that turns it into a gate is written and
not passed, and the day somebody agrees the objectives is the day it gets passed.

**One thing the instrumentation found on its own.** Wrapping the provisioning command in a span
meant calling it end to end in a test for the first time, and that surfaced that `main` read the
module's agent root for one decision and a bound default for the next. They are the same object in
normal use, so there was no bug, and they disagree the moment anything redirects one of them.
Passing the root explicitly fixed it, and the tests that found it took the untested part of that
command from thirty uncovered lines to eleven.

**Added 2026-12-04: the platform says where its own health is, rather than publishing it and
hoping.** The service levels, the incidents, the budgets, the scorecard and the roadmap are
rendered into the summary of every build, which is the page somebody already lands on when their
change is checked. That makes the health visible and leaves finding it as the reader's problem,
and health nobody is told about is health only its author reads.

So the golden path prints where it is, on the clear run and on the stopped one. The stopped one
is the reason. A Builder who has just been refused is asking exactly one question, which is
whether it was them or the platform, and that is the single moment they will not go looking for a
dashboard to answer it. It is a signpost rather than a reading, deliberately: a local run has no
history to measure against, and printing a number computed from one run would be the `not
comparable` mistake again in a smaller place.

What this still does not do is put a standing dashboard in front of anybody, and that is not an
omission to fix by building one. A dashboard has an audience of one here, and building it would
be the platform measuring itself for its own comfort. The build page is a real surface with real
readers the day there is a second person, and the documents are already on it.

## D22 · Incidents are discovered, not declared, and a budget nobody can measure is not a full budget

**2026-12-03 · reliability**

Module 5, component 2. An incident register, blameless postmortems, and error budgets that govern
the pace of change.

**The register is reconciled against the forge, and an unaccounted window fails the build.** A red
window on the default branch is an incident whether or not anybody wrote one down, so the list
comes from the run history and `reliability/incidents.toml` has to account for every window in it.
This is the decision the rest of the module hangs on. A register of the incidents somebody
remembered to file is a register of the comfortable ones, and what gets left out is not random:
it is the embarrassing ones and the ones nobody noticed, which are the two kinds worth reading.
The cost is real and I accepted it. The build goes red when the register falls behind, which means
a postmortem is now a thing that blocks shipping rather than a thing to get to.

**A postmortem may not name a person, enforced at load.** `who`, `blamed`, `responsible` and
`at_fault` are load failures, and `what_would_have_caught_it` is required. Blameless as a stated
value is a poster. The reason it is a load failure rather than a convention is that the register
only works if it is honest, a register that names people is one people stop filing honestly, and
once it is unreliable the only remaining source is the forge, which knows something went red and
nothing about why. The required field is the positive half: who did it is never an output, and
what would have stopped it reaching anybody is the only answer that changes the next one.

**Consecutive red runs are one incident, and it cost something.** Counting each red run separately
turns one problem fixed on the third attempt into three incidents with a flattering mean. The same
rule the scorecard uses, for the same reason. Where it showed was INC-02: one window held two
unrelated causes, a base image finding and a `pytest | tail -2 && git commit` that took its exit
status from `tail`, and the entry has to carry both. A rule that is right on the number and lossy
on the detail, which is worth writing down rather than discovering later.

**The three incidents are real and two of them are mine from this week.** INC-01 is the image gate
blocking on a Debian package nobody could patch, twenty five minutes. INC-02 is the same cause
unfixed and only carried, plus a masked exit code, twenty three minutes. INC-03 is four tests
reading build output that exists on my machine and not on a clean checkout, seven minutes. MTTR is
18.4 minutes and falling, which is a number with three data points behind it and is written here
with that said rather than quoted.

**Error budgets, and the one that matters: an unmeasured budget must not read as healthy.** Three
of the five objectives have too little history to report. The tempting default is to treat an
unmeasured budget as full, because that is the answer that lets work continue, and it is wrong in
the flattering direction every time. An unmeasured budget reads `unknown`, the pace it recommends
is `unknown`, and an unknown budget blocks the overall recommendation rather than being rounded
into a reason to ship. "We do not know how reliable this is" and "this is reliable" are different
sentences and only one of them argues for going faster.

**How far past a budget is, is not rounded off.** Overspent four times over is a different
situation from overspent by a tenth, and a floor at zero, or at minus one, hides which of the two
it is in the direction that looks better. SLO-05 currently reads 81 percent against 90, which is
the budget spent and 88 percent past it, and the document says so in those words.

**The budget cannot fail a build, on purpose.** Every other gate in this repository blocks, and
this one does not, which is the inconsistency to defend rather than hide. A budget that stops the
pipeline is a gate wearing a budget's name, and the first person who disagrees with it routes
around it and takes the conversation with it. What the step publishes is a recommendation with its
evidence attached, which is what lets somebody overrule it on the record instead of quietly. There
is a test that the command returns zero when a budget is spent, so the day somebody turns it into
a gate, they have to delete a test that says why not.

**The runbook is resolved against the repository, and a renamed step fails the build.** A
runbook is accurate on the day it is written, and its failure mode is not being wrong but going
wrong silently. The moment that is discovered is the single moment its cost is highest, because
somebody is reading it during an incident. So every mechanism `reliability/response.toml` names
is checked at load: `test:` has to name a test that exists, `step:` a workflow step that exists,
`module:` something that imports. Renaming a step now breaks the build rather than the response.

**Resilience is engineered by blast radius, and the client rule is a load failure.** Each failure
mode says who it costs: the client's work, one Builder's afternoon, or only the view of the
platform. Three values, deliberately coarse, because a nine point severity scale is one nobody
agrees on twice and the only question that changes what gets engineered is which of those three
it is. A mode with `blast = "client"` that is not tested refuses to load. "Engineer resilience
where failure hurts most" is a sentence on a slide until something stops a build, and that is
where it stops one. Nine modes: eight tested, one, two agents running at once, written in as
designed and never exercised, because nothing has ever run two and a test that starts two
containers would prove that two containers start.

**Triage is the one stage with no automation, and says so.** Deciding how much something matters
is a judgment about who is affected, and the platform does not know who its users are. A severity
the platform invented is a severity nobody believes. That also makes visible which stage cannot
run while everybody is asleep, which is the one to staff first. There is no on call rota and the
file says why in those words: one person is not a rotation, and writing a rotation of one down
would make the document worse than blank, because somebody would then rely on it at two in the
morning. The bar for adding one is a second person and a paging threshold tied to the symptom
objectives rather than to every red build.

**What I got wrong.** The budget module read the objectives' targets through the service levels'
private parser, which is one import away from a second place where "90%" is turned into a number,
and the two drift the day either sentence changes. It is now a public `slo.target(objective)`, one
parse, one source. Smaller, but it is the same mistake as emitting counters beside spans and I had
just written the paragraph about that.

Two more, both found by running the thing rather than by reading it. The run history was collected
at the end of the build, so the first green run reported SLO-05 as unobserved in the service
levels and as spent in the error budgets, in the same build, from the same workflow. Two documents
from one run disagreeing is worse than either number being wrong, because it is what somebody
finds in a review. The history is now read once, before anything measures from it.

And three modules each wanted a test called `test_the_document_prints_when_nothing_is_asked_for`.
Python rebinds a name, so the second silently replaced the first, pytest collected one test and
reported one pass, and the only trace was two lines of coverage moving in a suite of nearly four
hundred. A silently deleted test is worse than a missing one, because the suite still reports the
thing as covered. There is now a structural test that fails the build when two tests in a file
share a name, and it was mutation checked by adding one back.

**What this does not do.** The incidents are the platform's own, in a repository with one author,
and nothing here has ever been an incident for somebody else. The register's mechanism holds at
any size; the three entries in it describe a platform with no users. And the budget recommending
`stabilise` agreed with what was actually being built the day it first said so, which proves
nothing. The honest test of an error budget is the first time the recommendation and the plan
disagree.

## D23 · A roadmap nothing checks is a list of preferences

**2026-12-04 · product, flow**

Everything else in this repository is checked against something. Measures name a source. Controls
carry evidence. Incidents are reconciled against the forge. A roadmap is a list of sentences
about what matters to users, written by the person holding the pen, and once it is written down
a preference is indistinguishable from a need. It is the easiest document here to write
dishonestly and the only one nothing was checking.

**So every item names what put it there, and the name is resolved at load.** `driven_by` points
at one of the four things in this repository that are already evidence: a scorecard measure, an
entry in the feedback register, an incident, or a service level. An item pointing at nothing
fails the build. This is the mechanism the incident response already uses on the tests and
workflow steps it names, and it is here for the same reason: a document about the repository goes
stale silently, and silence reads as still true.

Twelve of the fourteen closed items were put there by somebody outside this repository. That
ratio is on the document every run, because it is the only evidence the loop is a loop rather
than a plan with a loop's name on it.

**Value is who receives it, not who does the work.** `worth_to` is three words rather than a
score, because a score invites arithmetic on numbers somebody invented and the arithmetic then
carries an authority the numbers never had. Builder, client, platform. Platform work that removes
a wait a Builder was sitting in is worth_to builder, by its effect. Labelling by who does the work
is exactly how a platform backlog fills with the platform team's own conveniences while every
item still looks justified.

The ordering rule is enforced: among open items, nothing worth only to the platform may be ranked
above something worth to a Builder or the client. R-18 is the live case and it is real. The
coverage baseline is thirty one lines edited by hand in the same commit as every new module, the
platform team pays that on every change, and nobody else can see it. It sits last and it moved
down a place the same day, because INC-04 put a client item in front of it. A rule that has never
cost anything has never been tested, and this one costs something on the day it was written.

**Retiring and cancelling are different, and the loader will not let them blur.** `retired`
requires a ship date, because taking out something nobody was ever offered is cancelling, and
calling it retirement is how a platform claims a discipline it has not practised. There is a
`cancelled` state, it costs nothing to use, and that is precisely why the distinction has to be
enforced rather than left to good intentions.

`retired` also requires `measured_by`. Retiring on a hunch is the normal failure, and it is
invisible afterwards: the thing is gone, nobody can check, and the platform gets credit for a
discipline it performed once by instinct.

**One retirement, and it was measured.** Consuming somebody else's base image, shipped 6 November
and retired 3 December against the image gate's own firing history: two blocks in seventeen days,
both on a fix Debian had published and the upstream image had not taken, both parked in the
exception register because waiting was the only response available. Two firings on one cause is
not bad luck. One cancellation sits beside it, pinning every package version for a reproducible
build, which would have reintroduced the waiting with more steps.

**Feedback is a register with a disposition, not a collection.** Every entry either names the
roadmap item it became or says why it was declined, and the loader refuses both and neither.
Feedback with neither is feedback that was collected, and collecting is the easy half and the
half that gets reported. Two of the sixteen entries were declined, with the reasons published:
a path the platform does not choose, and a complaint the person withdrew in the same breath. A
register where everything was accepted is a register nobody read critically.

The entries are roles rather than names. This repository is public, so naming the people who ran
it puts their names in it, and the incident register already refuses `who` for its own reason.
The same rule in a second place, for a second reason.

What is counted rather than failed on: thirteen entries came from people and three from the
platform's own instruments. A platform that hears only from its instruments hears only what it
already thought to measure, which is a comfortable kind of deafness, because the instruments
agree with the person who chose them. The split is on the document so the day it tilts is visible.

**The platform team's own flow, and the number the module refuses to produce.** The question is
not how fast the platform team is. It is whether Builders are waiting on it, because a platform
team that has become the thing people queue behind has turned a self service product back into a
ticket desk, and from the inside that looks like being busy and useful.

The queue half is structural: every open item says whether it is blocked by the platform team, by
somebody else, or by nothing. Nothing is currently blocked by the platform team, and the document
says in the same breath that this reads well and means little, because it is a queue with one
person in it. Its only honest use is as the baseline the day a second person joins.

The clock half comes from this workflow's own run history: written to green is the lead time,
started to finished is the build. The build is ninety one percent of the platform team's own
cycle, so the constraint on it is its own pipeline. Both numbers carry the same limit, which is
that on a repository with one author and no review a lead time measures a person and a pipeline
rather than a delivery system. The share is the part that survives the limit, because it is a
ratio of two things measured the same way.

And the one it will not produce. **How long a Builder waits is reported as not measurable, never
as zero.** There has only ever been one user, so every wait statistic the code could compute is
an empty set wearing a healthy number. This is exactly the trap the adoption census fell into on
its first run in CI, where a clean runner with no agents on it produced a hundred percent
adoption that was arithmetically correct and completely wrong. A measure whose best possible
value and whose uninformative value are the same number has to say which of the two it is looking
at, out loud, every time. `builder_wait` has no branch that returns a figure, two tests assert
that no zero ever appears where the number would go, and breaking either one is the only way to
make this platform claim nobody is waiting on it.

**What I got wrong.** A test I wrote asserted `complaint in why` over a table of drivers where
the valid rows had an empty complaint, and `"" in anything` is true. Nine cases, five of them
passing unconditionally, in the test that proves the resolution rule works at all. It is the same
family as the three tests that silently shared a name last week: a test that cannot fail is worse
than a missing one, because the suite reports the thing as covered.

The flow module also hard coded the committed roadmap, so the branch that reports a load failure
could not be reached by any test. Coverage found it, the same way it found the shadowed test, and
the fix was to give the command the same two arguments its sibling already took.

And the first version of the cycle table printed a two minute lead time, a one minute build and a
ninety one percent share, three numbers from one run that a reader cannot reconcile. Rounding
rather than arithmetic, but it is the SLO-05 lesson again at a smaller size: two numbers from one
run that do not add up is what somebody finds in a review, and it costs more than either number
being wrong.

**What this does not do.** It does not prioritise by value in any sense a product manager would
recognise. Three words is not a model, and anything finer would be invented. It cannot tell
whether an item was worth doing after it shipped, because that needs adoption and adoption needs
a population. And the whole flow half is a baseline rather than a measurement: with one user
there is no queue, no contention and no wait, and the most this can honestly do today is make
sure that when those exist they are already instrumented and that nothing in the meantime reports
their absence as health.

## D24. Two measures that did not add up, and the one run in both denominators

**2026-12-11.** The assessor read the Module 5 hand in and found that change failure rate said 17
percent while SLO-05 said 81 percent of changes left the branch green. He guessed different
windows and said it was worth a line explaining. It was not different windows, and the line would
have been false.

At the hand in build there were 42 runs: 34 green, 7 failed, and 1 with no conclusion at all. The
containment workflow collects its own run history while it is still running, so its own run
arrives in that history with no verdict yet. It sat in the denominator of both measures. 81 plus
17 is 98, and the missing 2 percent is that one run. Reproduced exactly from the forge before
anything was changed, because a guess about why two numbers disagree is how the wrong one gets
fixed.

**What counts as a change is now decided in one place.** `collect.settled()` keeps the runs that
reached a verdict, and both the velocity measure and SLO-05 read the history through it. A run
still in flight is not a change that failed and not a change that passed. The scorecard also
publishes how many were set aside, because a filter nobody can see is the next thing to go wrong.

**Why this is D23 again.** That one was two documents from one build disagreeing, because the run
history was collected at the end of the workflow and read at two different moments. This one is
two measures disagreeing because they each decided for themselves what a change was. Same shape:
neither number was wrong on its own, and only the pair of them showed it. The first fix was to
read the history once. This one is to define the population once.

**What I got wrong, and it is the part worth keeping.** I had already written in the Module 5
rationale that two numbers from one build not adding up is what somebody finds in a review, and
that it costs more than either number being wrong. I wrote that about SLO-05 and the error
budgets, shipped this in the same hand in, and did not look for the third instance. Writing the
lesson down is not the same as applying it, and the test that now exists is the one that would
have caught it: it asserts that the failure rate and the green share add up to one over the same
history, which neither measure can assert about itself.

**What this does not do.** It does not make the two numbers agree by construction, and it should
not. They are different questions over the same population and they are allowed to move apart.
What is enforced is that they are asked of the same population, so that a reader who adds them
is not being misled by a filter one of them applied and the other did not.
