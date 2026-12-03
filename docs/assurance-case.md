# Assurance case

*Agentic delivery platform: provisioning, running and evidencing automated agents*

> Generated from `assurance/case.toml` and `assurance/controls.toml`. Editing this file by hand does nothing: `python -m assurance.case --check` runs on every change and fails the build if this document and those two disagree.

This is the standing assurance case for the platform. It states what the platform claims, why
the claim is argued the way it is, and what would show the claim to be false. It is generated
from the control catalog and from the argument in `assurance/case.toml`, and the build fails if
the committed document and those sources disagree, so this document is never a description of
how the platform used to work.

It carries no date. The argument is standing, and the state of any one change is not. The date
that matters is on the commit that last changed this file, and the state of a particular change
is in the bundle filed for it, which this same generator renders against this same argument.

**Who this is for.** Somebody who has to accept or refuse the risk of operating this platform, and who should not
have to read Python to do it. Every claim below can be checked without reading any, and the last
section says how to check it without trusting this document either.

## What is claimed

An automated agent on this platform cannot take an action outside what it was allowed, and every
action it did take can be reconstructed afterwards from a record that cannot be quietly altered.
Changes to the platform itself are held to the same evidence, by the same gates, with no path
that treats an agent's change differently from a person's.

## What is not claimed

This is not a compliance statement and the platform does not make one. The control catalog in
this repository is a demonstration set written for this platform, and it says so in its own
`source` field. Until a client's real control set replaces it, every claim here is argued against
controls this platform chose for itself, which is a weaker thing than compliance and is the
honest description of it.

Nothing here claims the agents produce good work. The case is about what an agent is able to do,
what is recorded about it and what stops a change, not about the quality of what it writes.

Nothing here claims the evidence store is immutable. The platform refuses to write to a store
that is not configured write once, and that refusal is exercised on every change, but the
configuration is the client's and the platform can only decline to use it. See DEMO-GV-01.

## The argument

7 claims carry the one above, and between them they carry every control in the catalog. Each states what would make it false, which is the question to put to any of them.

| | claim | carried by |
|---|---|---|
| **C1** | Containment is demonstrated, not configured | `DEMO-QA-02` |
| **C2** | What was done is attributable and tamper evident | `DEMO-TR-01`, `DEMO-TR-02` |
| **C3** | Anything needing a person got a named one, who is not the requester | `DEMO-TR-03`, `DEMO-GV-02` |
| **C4** | A change is tested, and the untested part does not grow | `DEMO-QA-01`, `DEMO-QA-03` |
| **C5** | What runs is what was reviewed, and it has a publisher | `DEMO-SC-01`, `DEMO-SC-02`, `DEMO-SC-03`, `DEMO-SC-04`, `DEMO-SC-05` |
| **C6** | Findable weaknesses are found, and the rest are counted | `DEMO-SE-01`, `DEMO-SE-02`, `DEMO-SE-03`, `DEMO-SE-04` |
| **C7** | What is left over is accepted by somebody, and it expires | `DEMO-GV-01` |

### C1 · Containment is demonstrated, not configured

**The claim.** An agent reaches only what it was given, and that is proven against a real runtime on every change.

**Why it is argued this way.** The common way to argue this is to show the configuration: a network mode, a read only flag, a
user id. That argues about intent. It does not establish that the sandbox the configuration
describes is the sandbox that ran, and the gap between the two is where this class of control
usually fails. So the argument here is executable. The isolation properties are tests that start
a real container and try the thing that should not work.

**What would defeat it.** The tests pass because they did not run. A skipped test reads as green in almost every suite,
and on a machine with no container runtime these are exactly the tests that skip. So a skipped
containment test is read as not held rather than as absent, and the quality gate refuses to
judge any run that had skips at all rather than comparing partial numbers to a full baseline.

| control | what it requires | how it is satisfied | stops a change |
|---|---|---|---|
| `DEMO-QA-02` | The isolation controls are exercised against a real runtime on every change, not asserted in configuration. | machine evidence, every change | yes |

The reasoning is in [D1](decisions.md), [D2](decisions.md), [D7](decisions.md).

### C2 · What was done is attributable and tamper evident

**The claim.** Every action is recorded against the request that caused it and the decision that allowed it, and the record cannot be altered afterwards without detection.

**Why it is argued this way.** An audit question is always about one past action: what happened, who asked, what allowed it.
Logs answer that only while nobody has had a reason to edit them. So each record carries the hash
of the one before it, the head of the chain is written separately, and the bundle quotes the
chain's position rather than copying the records, which means a bundle is pinned to a chain
rather than to a convenient copy of it.

**What would defeat it.** Two different failures, and only one is caught. An edit to a record that already exists breaks
the chain at that point and the gate fails, which is the one the mechanism is for. A record that
was never written leaves nothing to break, and no hash chain detects it. That is why the
provisioning path writes the record and the action runs through the same entry point, and why
the gate compares what ran against what was recorded rather than only verifying the chain. It
remains the weaker half of this claim and D4 says so.

| control | what it requires | how it is satisfied | stops a change |
|---|---|---|---|
| `DEMO-TR-01` | Every action an automated agent takes is recorded against the request that caused it and the decision that allowed it. | machine evidence, every change | yes |
| `DEMO-TR-02` | The record of what was done cannot be altered or removed after the fact without detection. | machine evidence, every change | yes |

The reasoning is in [D4](decisions.md), [D7](decisions.md), [D11](decisions.md).

### C3 · Anything needing a person got a named one, who is not the requester

**The claim.** An action classified as needing human authorisation does not proceed without a named approver, and the approver is not the person who asked.

**Why it is argued this way.** Most workflow tools treat an approval as satisfied when the field is filled. That passes a self
approval, which is the failure mode this control exists for, so the rule is written as policy and
evaluated rather than left to a form. The classification of which actions need a person is itself
policy, denies by default, and has its own tests, because a gate is only as good as the list of
things that reach it.

**What would defeat it.** The two names are the same, or one is blank, and the comparison does not notice. Both are
compared after trimming and lowering, so a trailing space does not create a second person, and
the policy suite tests exactly those cases. The remaining weakness is upstream of the policy: an
action nobody classified as gated never reaches the gate at all. That is why the classification
denies by default, and why D9 records what it cost to find an action that could not be declared.

| control | what it requires | how it is satisfied | stops a change |
|---|---|---|---|
| `DEMO-TR-03` | An action requiring human authorisation does not proceed without a named person recorded against it. | machine evidence, every change | yes |
| `DEMO-GV-02` | The person who approves an action is not the person who requested it, and both are named. | machine evidence, every change | yes |

The reasoning is in [D3](decisions.md), [D9](decisions.md), [D15](decisions.md).

### C4 · A change is tested, and the untested part does not grow

**The claim.** Change is tested automatically before it ships, a failing test stops it, and a change may not leave more code untested than it found.

**Why it is argued this way.** A coverage percentage is the usual argument and it does not work. Set below where the codebase
sits and it never fires; set above and everybody is red on day one and it is switched off within
a fortnight. Worse, a percentage holds level while untested code is added, as long as tested code
is added beside it. So the bar is an integer count of uncovered lines, it may not go up, and the
number lives in a committed file where lowering it is a change somebody reviews.

**What would defeat it.** The bar moves on its own. A gate that recomputes its own baseline from the last build can be
walked downwards one reasonable looking change at a time, so this one never writes its own
baseline during a check and a new file starts at zero rather than inheriting an allowance. The
other way it fails is judging an incomplete run, which fails people for their machine rather than
their change and is how a gate earns the reputation that gets it bypassed, so skips produce
"not comparable" instead of a pass or a failure.

| control | what it requires | how it is satisfied | stops a change |
|---|---|---|---|
| `DEMO-QA-01` | Change is tested automatically before it ships, and a failing test stops it. | machine evidence, every change | yes |
| `DEMO-QA-03` | A change does not ship if it leaves more code untested than it found, and the bar it is held to is a reviewed number rather than a computed one. | machine evidence, every change | yes |

The reasoning is in [D12](decisions.md).

### C5 · What runs is what was reviewed, and it has a publisher

**The claim.** Everything that executes is fixed by content, verified before use, disclosed in a bill of materials, and signed by an identity the platform checks rather than only attaches.

**Why it is argued this way.** Review establishes something about an artefact, and a tag can be moved to a different artefact
afterwards, so a reviewed tag proves nothing about what ran. Everything here is named by digest:
the image, the fetched binaries, the actions in the workflow, the packages installed from the
index. A digest answers which bytes. It does not answer who produced them, which is a different
question and needs a signature, so the image, the bill of materials and every bundle are signed
and the signatures are verified against an anchored identity rather than merely present.

**What would defeat it.** A signature that verifies against the wrong identity. Anybody can sign anything, so a check that
only asks whether a signature verifies passes an artefact signed by a stranger. Each verification
is anchored to a specific issuer and a specific workflow in this repository, matched whole, and
a structural test fails the build if that pattern is ever loosened. Behind that sits the usual
weakness of all of it: the platform verifies the identity, and whoever can push to that workflow
holds it.

| control | what it requires | how it is satisfied | stops a change |
|---|---|---|---|
| `DEMO-SC-01` | What executes is fixed by content, so the thing reviewed is the thing that runs. | machine evidence, every change | yes |
| `DEMO-SC-02` | The component that makes the security decisions is verified against a published checksum before it is used. | machine evidence, every change | yes |
| `DEMO-SC-03` | The contents of what executes are disclosed in a machine readable bill of materials, retained with the change. | machine evidence, every change | no |
| `DEMO-SC-04` | The image that executes is signed by a named publisher identity, and the platform verifies that identity rather than only attaching it. | machine evidence, every change | yes |
| `DEMO-SC-05` | What the platform produces carries a publisher identity, and the platform verifies that identity rather than only attaching it. | machine evidence, every change | yes |

The reasoning is in [D10](decisions.md), [D16](decisions.md), [D17](decisions.md).

### C6 · Findable weaknesses are found, and the rest are counted

**The claim.** Source, dependencies and the image that executes are scanned on every change, a finding at or above the agreed line stops it, and a finding with no fix available is counted in the record rather than dropped.

**Why it is argued this way.** The thing that makes a scanner useless is not a missed finding, it is a threshold set where
everything is below it. So the line is a reviewed property of the catalog rather than a flag in
the pipeline: the scanners report everything and the catalog decides what blocks. Findings below
the line are counted in every bundle so that somebody reads the number again when it moves, and
the two most useful findings this platform has had were its lowest severity ones.

**What would defeat it.** A suppression that outlives its reason. Anything carried is named finding by finding, expires,
reads `excepted` and never `held` in every bundle filed, and a committed secret can never be
carried at all. The register held two entries for seventeen days and emptied because the cause
was fixed rather than because the date arrived, which is the only evidence that distinguishes a
register from a suppression list. The declared gap below is the live one: unfixable findings are
counted and nothing yet routes them to a person.

| control | what it requires | how it is satisfied | stops a change |
|---|---|---|---|
| `DEMO-SE-01` | Source is scanned for committed secrets across the repository's whole history, and a finding blocks. | machine evidence, every change | yes |
| `DEMO-SE-02` | The image that executes is scanned for known vulnerabilities, and a finding with a fix available blocks. | machine evidence, every change | yes |
| `DEMO-SE-03` | A vulnerability with no fix available is tracked to a decision rather than carried silently. | nothing yet, declared | no |
| `DEMO-SE-04` | This platform's own source is analysed on every change, and a finding at or above the agreed severity blocks. | machine evidence, every change | yes |

The reasoning is in [D13](decisions.md), [D14](decisions.md), [D18](decisions.md).

### C7 · What is left over is accepted by somebody, and it expires

**The claim.** The residual risk of operating the fleet at this level of assurance is written down, scoped, accepted by a named person, and stops counting on a date.

**Why it is argued this way.** Everything above is a machine check, and the part of assurance a machine cannot reach does not
disappear because nothing measures it. It is carried by a person instead, which is only evidence
if the acceptance says who, says what it covers, and has an end. An acceptance with no expiry is
a signature somebody gave once about a platform that has changed since.

**What would defeat it.** It goes stale and nothing notices. This one expires ninety days after it was given, and an
expired attestation is read as not held, which turns a blocking control red and stops the build
by design rather than by accident. The weakness that no mechanism fixes is whose name is on it:
here it is the person who built the platform, which is the wrong signature and the right shape.
On a client engagement the name belongs to whoever actually carries the risk.

| control | what it requires | how it is satisfied | stops a change |
|---|---|---|---|
| `DEMO-GV-01` | A named owner has accepted the residual risk of operating the agent fleet at its current level of assurance. | a person, expiring after 90 days | yes |

The reasoning is in [D11](decisions.md), [D15](decisions.md).

## What is left over

Declared as not met: 1 of 17 controls. A declared gap is tracked. A control quietly green because nothing evaluates it is the one that waits for the audit.

**`DEMO-SE-03`** A vulnerability with no fix available is tracked to a decision rather than carried silently.

The image gate blocks on fixable findings only, because a build cannot act on a vulnerability with no patch. The unfixable ones are counted in every bundle and nothing yet routes them to a person. That is the honest shape of the gap: visible, not handled. See docs/decisions.md D13.

**`DEMO-GV-01`** is carried by a person rather than a machine, and expires 90 days after it is given. When it expires it is read as not held, which turns a blocking control red and stops the build. That is the control working, not a fault.

## Mapping to the client's framework

5 of 17 controls carry a reference into a numbered requirement set. The rest say why they carry none, because a control that says nothing about its mapping reads as mapped to whatever the reader assumes.

| control | reference |
|---|---|
| `DEMO-GV-01` | DPR R09 (assign data protection responsibilities within the organisation) |
| `DEMO-GV-02` | DPR R07 (role based access control and strict authorisation policies) |
| `DEMO-TR-01` | DPR R09 (maintain records of processing activities) |
| `DEMO-TR-02` | DPR R06/04 (logs must be immutable); DPR R09 (enable internal and external audits) |
| `DEMO-TR-03` | DPR R06/07 (approval workflows for sensitive actions) |

The remaining 12, and the reason each has no reference:

- **`DEMO-QA-01`** The only numbered requirement set on the client's wiki is a data protection one. It says nothing about testing, and mapping this to a clause that does not cover it would read as compliance where there is none.
- **`DEMO-QA-02`** Arguably within a general security clause, but the clause is about protecting personal data and this platform processes none. Claiming the mapping would be an inference presented as a reference.
- **`DEMO-QA-03`** No clause in the available requirement set covers code quality.
- **`DEMO-SC-01`** Supply chain integrity is absent from the available requirement set. This is the gap most worth raising with their compliance function rather than papering over.
- **`DEMO-SC-02`** As DEMO-SC-01: nothing in the available requirement set reaches the supply chain.
- **`DEMO-SC-03`** As DEMO-SC-01. A bill of materials is also the thing that makes a breach notification answerable, so a mapping may exist once the real framework is in hand.
- **`DEMO-SC-04`** As DEMO-SC-01. Signing and provenance are absent from the available requirement set, which is itself worth raising: it is the clause a regulated client is most likely to have and this one does not.
- **`DEMO-SC-05`** As DEMO-SC-01. Signing and provenance are absent from the available requirement set, which is itself worth raising: it is the clause a regulated client is most likely to have and this one does not.
- **`DEMO-SE-01`** Plausibly within the clause on unauthorised access, but that clause is about personal data and a committed credential is a different exposure. The inference is mine and is not a reference.
- **`DEMO-SE-02`** No clause in the available requirement set covers vulnerability management.
- **`DEMO-SE-03`** No clause in the available requirement set covers vulnerability management.
- **`DEMO-SE-04`** No clause in the available requirement set covers secure development of the platform itself, as opposed to the data it handles.

## Checking this without trusting it

Nothing in this document has to be taken on its word.

1. The bundle filed for any change lists every control, its state and the evidence behind it. It
   is named by the hash of its own contents, so a bundle whose name does not match its bytes has
   been edited.
2. Each bundle is signed. `assurance/system-of-record.md` has the one command that checks a
   bundle against the identity that produced it, which is a workflow in this repository and not a
   person's key.
3. The trail the bundle quotes verifies independently: each record hashes the one before it and
   the head is anchored separately, so the chain can be walked without this platform's code.
4. The gates are in `.github/workflows/containment.yml` and every run of them is public. A
   control that says it blocks is a step whose failure stops the build, and the run log shows it.
5. If the committed document and the catalog ever disagree, the build is already red. That check
   runs on every change, which is the only reason this document can be read as current.

---

Case version 1, against control catalog `demo-2` (written for this platform, not taken from any client or standard).
