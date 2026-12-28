# Deterministic VBus request protocol — ownership, fairness and resilience

PR #59 / DeltaSol 1.3.36. Technical companion to [RESOL BX Plus research §5.3.2](RESOL_BX_PLUS_RESEARCH.md#532-deterministic-vbus-request-protocol). This specifies the admission, progress, failure, ownership and event-driven demand details of that existing protocol. It does not create a new runtime architecture, acceptance tracker, priority class, persistent scheduler, queue, transport, writer or observation store. Where scheduling wording is ambiguous, this refinement defines the shared fair boundary contract; the existing request classification, safety, observation provenance, exact recovery, grant budgets, acceptance requirements and functional deadlines remain. The physical-grant/ownership/capacity refinement below is normative for the previously underspecified boundaries; dated measurement sections remain historical evidence, not alternate policies. Current candidate and qualification status are recorded in PR #59.

#### Fixed request classification

| Existing class | Intent |
| --- | --- |
| P0 | Explicit supported mutation, its necessary exact prerequisites, independent verification and uncertain-write recovery. No broad scan or replay. |
| P1 | Operational renewal and exact necessary control restoration, authorized scoped foreground reads and explicitly started/resumed live manual backup. A dependency indispensable to an actual write is P0 in that action. |
| P2 | Exact current missing or stale measurement/runtime status after independent eligible HTTP/passive source reconciliation. |
| P3 | Static renewal, retained ordinary properties, structural/failed-object inventory, automatic capture, new or active manual/automatic calibration. Calibration remains P3; offline export is not a grant. |

Class belongs to the request intent rather than property type. A read may receive the existing one-shot temporary promotion below; mandatory action prerequisites retain their actual class. Restoring applicable known operating controls and their exact dependencies has precedence, not all historical static properties. Keep existing capture packing: at most 16 ordinary eligible candidates or the existing at-most-four packed-weekly boundary, no crossing a packed group from the preceding scalar batch, subject to all actual guard/word/identity/transport limits. No change to archive size or calibration measurement contract.

The semantic owner explicitly binds recovery or action-dependency intent into
its exact `RefreshScope`. Names and weekly owners do not imply P0. Required
startup/control restoration is P1; only the actual authorized action's necessary
dependency verification or matching uncertain-write recovery is P0. Mandatory
projection and execution share the same required-scope builder, including relay
selection. The one-use physical permit carries that same scope and intent.

#### Ownership and request lifecycle

The coordinator is the sole admission authority, not the owner of all data. Keep the existing component boundaries:

| Existing owner | Owns / publishes | Must not decide |
| --- | --- | --- |
| Semantic planners and typed Setting/profile contracts | Current applicability, exact read/write scope, dependencies, outstanding names and due evidence | Bus admission or an independent priority reservation |
| HTTP/passive source owners | Independent exact source observations, quality, receipt time and identity | Active VBus scheduling or inferred write authority |
| DeltasolVBusCoordinator | Arbitration, bounded service sequence, exact admission and dispatch; one current service context | A second observation store, protocol transport or writer |
| RelayParameters / VBusSession | Actual legal read slot, load, cooldown, acquisition, wire operations, correlated outcome and positive release/recovery | Workload fairness, semantic completion or eligibility inferred from a lock |
| Existing capture, inventory and calibration owners | Their own exact remaining work/checkpoint, valid results, report and measured evidence | Lifetime bus ownership, separate admission predicates or priority escalation |
| Existing native action/reconciliation owner | Authorized mutation once, exact verified result, uncertain-outcome recovery | Cached write authority or mutation replay |

`RelayDiscovery` owns `hardware_pending` as derived, current-snapshot evidence.
It is meaningful only when profile, controller and changeset match. For that
context it remains pending while a module-registry pair or applicable native
output role is due, or while applicable input roles are due after the input
catalogue is verified; restored/cached or pre-refresh observations still need
live revalidation. Completion therefore requires a matching owner context and
no due module pairs or applicable input/output roles. Where the profile has an
input layout, the input catalogue must also be verified; an unverified input
catalogue cannot be treated as completed input coverage. This is distinct from
selector rotation, structural renewal and the inventory cursor/checkpoint;
`hardware_pending == false` alone neither proves those inventories complete nor
counts as a successful capture.

Scoped relay recovery is not a global configuration reset. After the same
controller, changeset and schema are verified, retain only live configuration
whose physical owner still matches and whose exact dependencies were not
changed by the recovered relay or module-registration evidence. Invalidate the
affected configuration and command bindings immediately; keep its former
values and timestamps as history, not authority. Do not retain live values when
the controller/layout check fails. A returning module or setting regains live
authority only after its own applicable evidence is positively verified. A
successful targeted relay grant does not finish control recovery while other
previously known relay bindings remain unverified; keep the existing recovery
scope active and revalidate the remaining installed relay cohort before
returning to ordinary inventory work. Bindings whose exact relay, setting, or
weekly owner remains pending recovery fail closed through the direct action
path, even if a later healthy grant makes coordinator status successful;
unrelated positively verified bindings remain usable. A command admitted
against a current exact relay may queue behind a held grant; if that grant
creates recovery debt before command admission, join the existing coordinator
recovery and revalidate the same controller, layout and relay binding before
dispatch. A request made while its authority is already absent, or whose
target changes during recovery, remains rejected. This pre-dispatch recovery
never retries a mutation whose dispatch may already have occurred.

After an exact dependent read succeeds, clear only that resolved read debt
before publishing the refreshed native projection, so command-authority
listeners can expose the verified entities. If entity publication is cancelled
or fails, restore the debt before notifying listeners; the affected commands
remain fail-closed until recovery completes.
The native-entity completion boundary includes only newly projected settings
named by that exact request or belonging to its requested weekly owners.
Unrelated collateral observations remain published but cannot hold the action
open. Keep the existing registration deadline, cancellation and fail-closed
recovery for every owned member. Qualification must observe positive exact
command bindings, not historical capability keys, and scoped read completion
must not be replaced by global Home Assistant task quiescence.
Alternative contracts can occupy separate physical grants. An inapplicable
variant must not overwrite an already verified compatible logical member or
create new retry debt for it. A positive later variant clears earlier quality.
Selector renewal must likewise preserve an existing positive action binding
whose exact dependency context already matches the renewed guard; incompatible
or unverified bindings still withdraw and retain their original read debt.
If an exact dependent reconciliation encounters an unconfirmed prerequisite,
retain a collateral member's earlier positive binding only when its complete
verified guard context remains current. Preserve its original physical
timestamp, unresolved read debt and incomplete scope; this is not new service
or completion credit. An explicitly requested member's failed read, a changed
guard, an unverified guard context or lost ownership still withdraws.

#### Native measurement publication and Recorder

Measurement entities publish the semantic value, current source identity and
data quality. Their `observed_at` and `packet_at` attributes describe the last
published semantic state; timestamp-only refreshes do not write those entities.
Do not copy each poll's derived packet age or duplicate "Last Updated" fields
onto every measurement entity. Preserve exact latest per-field receipt and
packet timestamps in the existing live native source inventory on the HTTP
communication diagnostic entity; gateway packet time is not proof of
controller capture time. A timestamp-only advance therefore does not produce
state changes for every unchanged measurement, while real value, quality,
availability, source or binding changes continue through the normal native
state and Recorder path. The current high-volume source inventory stays visible
for diagnosis but is not duplicated into Recorder history.

An inventory rotation is complete only after renewing the exact selector inputs
that determine the current selector plan, when those inputs belong to its
selector read layout. Exact, nonsensitive catalogue inputs consumed by the
plan are included there even when they are absent from its original base
layout. Such inputs participate in the existing bounded structural-selector
turn and completion predicate, rather than being optional preferences.
Explicit invalidation establishes a new selector-renewal boundary even when an
existing inventory checkpoint is resumed; an older boundary cannot satisfy
the new selector evidence requirement.
Completion records a current live attempt, not necessarily a positive value:
refusal, mismatch or unresolved evidence stays unverified and cannot restore
dependent command authority; it is eligible at the next bounded renewal.
Inputs owned by the native hardware registry remain governed by
`hardware_pending`. This includes `Solar_SystemId` when it is an exact
applicability input: a positively changed value invalidates its dependent solar
controls before publication, and those controls return only after the current
topology and their exact dependencies have been verified.
When a dependency is freshly read at its exact index and still matches a live
control's saved dependency context, retain that control's existing observation
and settle its redundant re-read obligation. Missing, refused, or differing
dependency evidence cannot settle the obligation; a disproved or otherwise
unverified binding requires an independent current control read before return.
While a selector remains unresolved, retain its dependent recovery debt only
for previously observed controls and weekly owners, not every theoretical
profile candidate. Keep that debt fail-closed but do not grant the dependent
reads until the selector is current: a refused, mismatched, or unresolved
selector attempt completes that bounded attempt without becoming positive
evidence, and the same selector/dependents become eligible again at the next
bounded renewal. Newly applicable, never-observed controls remain subject to
the existing inventory discovery after their selector evidence is current.

Calibration reads reuse exact indices from the current verified catalogue when
available. Each admitted probe still reads its complete planned values under
the live controller, schema and changeset checks and records its own physical
timing and release evidence; parameters without a compatible catalogue mapping
retain live name resolution. Catalogue metadata is never timing evidence.

An exact request is identified by its intent, current controller and applicable layout/contract, exact scope/read plan, expected source and observation version, and action identity where applicable. These are existing semantic facts, not a new persistent request object or global store. Deduplicate identical still-current work; different applicable scope is not identical just because it has the same priority. The age starts when the obligation becomes due/requested, not on each reconsideration. An independently committed fresh exact measurement satisfies that P2 demand before entry, but must not overwrite newer valid evidence. Required P0 checks remain live.

Use one lifecycle: pending → eligible or deferred/blocked → admitted and held → actually attempted and released → exact result committed, partially committed, refused, or superseded. Admission is not acquisition; acquisition is not observation; a finished session is not a finished task. Every admission is rechecked under the current existing slot immediately before entry; release/cleanup is unconditional on success, exception or cancellation. A pre-entry cancellation/deferral preserves age, checkpoint, attempt and service position. A held grant is not preempted by a new request or task cancellation; use the existing safe unwind/release or transport fault recovery, then stop further work and keep only confirmed applicable results. If the owner/layout or exact contract changes while waiting or held, invalidate only the affected scope, reject late incompatible publication, complete the safe release/recovery and re-plan from current authority. Never carry old-context promotion, service evidence, timing qualification or write authority into a different owner. A restart restores existing semantic checkpoints and retained identities (not live authority or a held slot); reconstruct runnable scope, verify identity/recovery, and begin the ordinary sequence. A real failure cannot be hidden by restarting that sequence on every poll.

Named ordinary scopes and resumed inventory members are planned locally from
the current compatible owner context, including names that also appear in the
selector layout. Each selected bounded property grant still verifies its own
live layout, physical owner and exact prerequisites. A repeated selector/header
grant must not replace an unexecuted dependent member. Physical service advances
the existing fair cursor; it does not settle other members of that scope.
Preparation, actual member execution and positive semantic completion remain
distinct. Partial results preserve unexecuted compatible members and their
original observation age across interleaving and replanning; refused or changed
prerequisites never become positive completion or new write authority.
A parameter with alternative guarded contracts is one obligation for its exact
native owner and name, not simultaneous obligations to execute mutually exclusive
variants. Its completion identity includes every bounded alternative contract;
one positively verified matching binding settles it. Missing readback, another
owner/layout or an incompatible contract cannot settle that obligation. Distinct
members and unresolved headers still require their own positive completion.
The physical header identity includes the current selector slice and packed
shape, selector/inventory cursors, pending cohort, hardware generation and
hardware cursors, rather than broad names alone. Its receipt records exact
positively verified selector members. An unknown header or subsequent
discovery continuation remains explicitly unprojected and cannot qualify a
complete-plan cost; a healthy physical release still earns fair service once.
An interrupting transport fault after partial progress publishes the compatible
checkpoint and then propagates the original fault; partial results must not
turn the failed update into a successful coordinator completion. Compatible
resumed property work finishes its selected members before incorporating new
failed-object retry demand. Retry ownership remains in the existing failed
objects; it cannot impose another preparation-only grant on unrelated pending
members. Weekly reference recovery follows the actual selected weekly members
and retains its existing live prerequisite checks.
The finite inventory attempt ledger also constrains added failed-object
members: already attempted members neither consume another grant in that cycle
nor lose compatible live observations merely because their object remains failed.
Broad rotation and failed-object retry are separate exact intents in the
existing inventory kind. A rotation covers its own finite members; remaining
failed-object demand is admitted by that same kind after the rotation finishes,
not merged into every preparation turn. Necessary operating retry names retain
their existing P1 path.
The ordinary preview and its projected targets reuse structural demand
preparation, due measurement plans and calibration eligibility only within the
same synchronous evaluation. Target-dependent due
scopes are recomputed; no preparation survives a new evaluation or grant boundary.

#### Deterministic selection and rate limiting

1. **Hard obligations.** At each safe grant boundary first consider eligible P0 and then genuinely necessary exact P1 control/owner/dependency restoration or a required operational action/freshness obligation that cannot safely wait for another bounded grant. A periodic observation becoming overdue alone does not make all routine demand hard. Use the existing exact recovery and mandatory freshness contracts to establish necessity; no blanket promotion by property type, manual task, HTTP outage or cached identity. An unresolved mutation blocks conflicting actions until its independent P0 reconciliation, not unrelated safely admissible work. Hard work does not erase an earned ordinary turn. Preserve the existing exceptional admission for narrowly necessary work, never for a bulk request. If continuing ordinary work would violate a known applicable hard constraint, defer it and expose that constraint.
2. **Ordinary service cycle.** At a legal opportunity not needed by hard work, the ordinary turn is P1 → P2 → P3 → P1. A specifically requested `MANUAL_BACKUP` shares the bounded P1 foreground kind; it has no additional interstitial phase or unconditional extra grant. Normal skipping of phases with no eligible work remains work-conserving. The next phase is retained across unrelated arrivals, reevaluation, interrupting hard grants and legitimate transport waits. Within each phase use the following cyclic kind order, starting at its next owed kind; skip kinds with no currently eligible scope.

   | Ordinary phase | Cyclic service kinds (one bounded grant) |
   | --- | --- |
   | P1 | operating refresh; one-shot promoted exact measurement; authorized foreground read/manual backup |
   | P2 | missing measurement/runtime status; one-shot promoted exact static read |
   | P3 | static renewal/retained properties; structural and failed-object inventory; automatic capture; calibration (new or active) |

   Within a kind select oldest eligible exact outstanding scope with a stable existing semantic-identity tie-break; foreground/manual backup shares the foreground kind, and all existing eligible inventory objects share the inventory kind. Select a finite compatible batch from that scope, without renewing unaffected already-attempted members as a substitute for pending work; advance to another owed member after the actual bounded attempt. Unfinished recurring work retains its checkpoint and the age of its still-unattempted members; a positively renewed member's next genuine renewal is a new demand. Apply the same rule to multiple admitted foreground jobs, so an active capture cannot monopolize its kind. No lifetime reservation. The class of a promoted request is temporary; the normal kind is retained when the step ends.

3. **Work conservation and shared service evidence.** Skip a phase with no eligible scope and consider the next in the same selection (no artificial wait or fake service credit). A semantic/safety candidate-specific denial does not deny other work. Reconsider other eligible candidates without changing the saved sequence when the candidate is genuinely non-runnable. A shared capacity wait for an otherwise valid owed candidate is different: preserve its turn until the next legal opportunity (see the physical-grant/capacity refinement); do not continually spend the capacity it needs on smaller ordinary grants. Do not retry the same denied candidate in a tight loop. Advance the phase and its served kind only on a real admitted, entered, correlated and positively released ordinary physical grant belonging to this live coordinator instance (including a correlated read refusal or an unresolved lookup that actually occupied and safely released the bus). Same-instance semantic supersession after entry may invalidate the result, but does not erase healthy physical service; an old coordinator instance cannot credit a new instance. The latter consumes the service opportunity, not verified progress or an exact-refusal promotion unless eligible under the retry contract. An acquisition failure, transport fault, unconfirmed/late deadline-failed release, pre-entry deferral or planned scope earns no healthy service credit; return to existing scoped transport recovery and preserve unattempted demand. Actual occupancy/failure remains measured even when no healthy credit is earned.

   The single coordinator retains the next owed ordinary phase and kind positions in its existing ephemeral execution state; not a new scheduler, queue, external service, persisted counter or workload-specific boolean. Every requester sees the same actual service disposition for the current phase and exact plan. After one real ordinary P2 service, ordinary P3 is owed even if other ordinary P2 demands remain or another arrives; no capture or calibration predicate may independently turn an already-served P2 phase into an unserved condition. A new exact hard obligation still wins. Conversely, if P1 or P2 are genuinely eligible and owed before P3, a P3 caller cannot bypass them. A completed P3 grant consumes that phase for *all* P3 kinds, not only its caller; it cannot leave a stale reservation for another kind. No separate handoff/admission decision in capture, inventory, calibration or a foreground task. Reevaluate exact demand after publication and at every safe boundary.

4. **Legal capacity.** Reuse `RelayParameters.load_wait`, `cooldown_remaining`, the existing grant packer and `parameter_read_slot`. Refine the existing rolling-load admission to use the selected candidate's compatible estimated occupied cost, not the unrelated previous grant's cost; retain the existing drained-budget oversized-grant and narrow hard exceptions. Separate demand cadence from actual bus occupancy. Check current controller identity, applicability, health, acquisition, legal spacing/backoff, rolling configured load, grant-local guards and applicable required freshness immediately before I/O. Wait without holding the ordinary lock; count actual occupancy of every grant, including hard work. The P0/exact recovery exception is the existing contract, not a bypass of safety, acquisition or release. No arbitrary sleeps, invented percentage, load increase, raised batch budget, extra timer or deadline. Required ordinary observation freshness remains an independent acceptance gate; allow fair lower-class work even when another *ordinary* observation is overdue, without treating a serviced slice as a renewed full cohort. If hard demand or legal capacity exhausts the opportunity, report actual overdue/blocked scope, constraint and next meaningful eligible event; do not make a false fairness/time promise. After constraint removal resume owed work without resetting age or losing partial results.

5. **Commit and resume.** One physical grant returns its own actual scope, entry/correlation/release and observed results through the existing execution path. A plan-only checkpoint returns no grant disposition. Internal continuation, resync, or subsequent verification must return to the same coordinator boundary before obtaining a new physical grant. Distinguish shared grant service evidence from the semantic result: a refusal or partial result cannot satisfy a positive observation, successful action, completed inventory or qualified timing profile. Publish independently confirmed P0/P1 current results promptly, update only verified exact timestamps, record actual quality and remaining names/cursor in the existing owner, then select again. Preserve applicable confirmed partial observations/checkpoints across interruption; a fault or stale result does not advance unattempted semantic scope. Reuse an existing compatible verified calibration profile until new independent positive evidence qualifies its replacement; no progress by a global session delta spanning unrelated foreground requests.

   Automatic capture may consume a live configuration observation instead of rereading it only when the existing snapshot proves the exact controller, changeset, catalogue name/index, current binding and observation time strictly after capture start. Reuse only one unambiguous nonsensitive scalar observation; never reuse retained/restored evidence or packed records without complete word coverage. The capture owner still commits that candidate in order, and remaining names still require ordinary bounded grants. This is semantic event reduction, not a physical grant or fairness credit.

   The append-only abstract compound-parent candidates preserve legacy checkpoint
   coverage and their read-only comparison projection. When the same capture has
   already committed the exact selector and uniquely selected typed child, that
   child is the stored word and fully supports the existing derived compound
   value. Record the abstract parent as `not_resolved` without another physical
   lookup/grant; do not report the derived value as a direct parent observation.
   If the selector, selected child, or typed compound evidence is not exact, retain
   the existing bounded live parent lookup. This does not remove candidate
   coverage or establish native SET recoverability.

The selection contract can be independently expressed as follows (behavioral pseudocode, not a new implementation API):

```text
on safe boundary:
    reconcile exact live demand and current owner
    if eligible legal hard P0 / necessary P1: service that exact grant
    else:
        consider ordinary phases cyclically from next_phase
        within phase consider kinds cyclically from next_kind[phase]
        attempt oldest eligible bounded scope under current legal guard
    if correlated, positively released healthy ordinary grant:
        next_phase = phase following actual served phase
        next_kind[served_phase] = kind following actual served kind
    commit only current, confirmed semantic outcomes in their existing owner
    reconsider at release or a meaningful eligibility event; after an actual
    correlated, positively released physical receipt, queue an immediate
    serialized refresh on the existing coordinator if a capture is waiting or
    the same coordinator still selects eligible work
```

The wake queues the coordinator's immediate refresh behind an in-flight update;
it does not use the debounced request API while that update holds the coordinator
lock. This removes the polling-floor delay between actual grants in a still-live
cohort without changing the one-grant-per-update boundary. The next selection
still passes through the same demand, fairness, admission, spacing, budget, and
release checks; no refresh is queued after the final ordinary obligation.
The first waiting capture likewise wakes this existing coordinator once when
its demand becomes live. Otherwise an owed ordinary grant can leave capture
waiting for the periodic polling floor before any receipt can continue the
cohort. Concurrent capture callers share that activation; it grants neither
priority nor ownership and adds no timer or separate scheduling loop.

**Conditional fairness bound.** Under continued feasible ordinary service opportunities, a continuously eligible kind is served within at most three times the number of kinds in its phase: P1 ≤ 9, P2 ≤ 6, P3 ≤ 12 actual ordinary grants (including its own grant). These are bounds in released ordinary opportunities, not seconds, full-task completion, guaranteed physical capacity or extra allowances. Hard preemptions and genuine legal waits are not counted. Within a kind, a finite older actionable backlog drains by oldest-first bounded attempts; newly arriving ordinary work cannot overtake the still-owed older work. An unresolved scope with a genuine refusal advances the scheduler but follows bounded read recovery; a non-runnable scope does not stall its siblings. If the exact request cannot feasibly be admitted, or ongoing hard work/transport recovery prevents these opportunities, the bound is not applicable: expose the constraint and retain demand. An otherwise runnable owed grant with temporary shared load/cooldown wait may not be starved by repeatedly admitting cheaper ordinary work. No unrelated deadline or required safety/freshness criterion is relaxed; the owner's scoped ordinary operating target change is documented below.

**Full-cycle work conservation and completion.** Scheduled full inventory is a finite cohort of exact applicable known/required selector, dependency and property identities, not a succession of unrelated polls. Preserve unattempted membership and existing checkpoint across partial grants, P0/P1/P2 interruptions, safe same-owner restart and unrelated arrivals. Keep the cohort's existing `hardware_refresh_after` boundary while its saved rotation is still pending; persist and restore that boundary with the compatible rotation cursor and pending cohort. If no coordinator boundary is latched, reuse the snapshot boundary only while that cohort remains pending, and start a new boundary only for a new cycle. Re-basing this timestamp on each coordinator refresh changes the selector renewal cutoff and resets `inventory_attempted`, repeatedly re-admitting already serviced work instead of draining the finite cohort. When the first-pass selector backlog is empty, the remaining unattempted structural renewals use the existing sixteen-word selector budget rather than four structural slots plus already observed preferences. Exact packed/identity guard accounting remains authoritative. Preferences already attempted inside the same cohort do not consume its remaining slots again; older preference evidence may use genuinely spare capacity. A refused selector with a current exact attempt is not a positive observation, but is no longer unattempted work. Positively proven inapplicability is terminal for that contract until a relevant dependency changes; unknown/refused evidence is outstanding unresolved recovery, not inactive. The existing bounded property suspension and periodic scoped recheck apply; suspension is not successful reconciliation. Only a relevant compatible dependency/layout change can reopen affected membership; do not reset unrelated progress.

Completion is an exact semantic predicate owned by the existing workload: the finite attempt cohort is exhausted only when all current members have been attempted or positively excluded; successful current applicable reconciliation additionally requires all required positive observations or positively disproved contracts and no required unresolved recovery. Keep attempt completion distinct from successful reconciliation and their actual timestamps. A retained historical control, aggregate session or selector count, lack of failed-object flags, or an empty temporary runnable set does not establish current coverage. Capture completes only with its exact compatible required verified data and atomic checkpoint; report unresolved entries rather than invent a complete backup. Calibration completes only with the existing verified sample/coverage/timing contract; a deferred, stopped or partial report is not qualification. Report remaining unattempted, unresolved/refused, inapplicable and confirmed scope using existing evidence. Retained ordinary configuration restoration remains P3 and uses the next safe fair coordinator opportunity while the backlog is actionable; the ordinary five-second scan interval is not a transport rate limit. A failed object marker does not prove every exact member in its unfinished `inventory_pending` cohort was attempted: restore a retained P3 member directly only while its current contract and physical owner match, it remains in that pending cohort, and no exact member failure evidence exists. Members with actual attempt/failure evidence remain on the existing bounded failure path. No blanket promotion, reset of untouched cohort or weakening of acceptance.

#### Retry and failure contract

Request type determines the fixed base priority. A first actual correlated refusal of an exact previously verified safe read earns one temporary priority step (P3 → P2, P2 → P1; P1/P0 stay at base). The same exact still-applicable demand is offered at its promoted kind's next fair legal turn, ahead of fresh lower-class work; an already owed ordinary kind must not lose its turn to newly promoted work. The earlier priority ordering means elevated offer at the next owed legal elevated kind, not unbounded absolute precedence over earned fair turns. This is the explicit resolution of the retry-versus-fairness ambiguity: if promotions keep arriving, ordinary operating, measurement and foreground scopes still receive their own bounded turns. An existing held grant is never interrupted. At most one promoted bounded exact grant per phase per ordinary cycle. The next actual correlated retry consumes the step; success, further attempted failure or superseded owner/layout ends it. If that promoted retry returns an exact correlated `read_refused` for a measurement member, retain its original observation and age but defer only that member until the existing 30-second measurement retry deadline. Its first refusal remains immediately eligible for the single promotion; the backoff prevents repeated failed probes on every coordinator refresh and does not suspend siblings or other eligible classes. A changed exact observation, plan, owner or layout is reconciled by the existing context invalidation. Later retries use the base kind and existing retry/backoff/suspension contract; no accumulating escalation, renewal of the step on reconsideration, promotion into P0, new queue or timer. A deferred attempt retains original age, remaining scope and unspent promotion. Unresolved lookup, inactive/invalid owner, transport admission/acquisition failure and broad archive/calibration job do not qualify as exact refused reads. A transport fault applies existing recovery/backoff; only an actually completed exact unresolved property observation counts toward the existing bounded property recovery; an unresolved lookup may qualify for bounded property recovery under that existing rule without qualifying for priority promotion. The existing bounded property recovery below is authoritative; positively changed dependency or verified action can re-admit affected scope, not replenish retries merely by waking the coordinator.

An uncertain mutation is exact P0 verification/reconciliation by definition, not increased priority of a repeated write. Recovery may retry the necessary read, never automatically replay an ambiguous mutation. No cached value, lock, returned TCP response without current correlation or confirmed late/incomplete release is independently sufficient for native action success. Record actual fault/release outcome; prevent overlapping unsafe grants until existing transport recovery has established a legal owner and release. A real fault triggers scoped recovery, while unavailable relevant owners block their exact work; independently usable sources and other eligible scope continue when legal. Source/owner return re-admits only still-applicable work; a loss or change of identity invalidates affected live authority, not recoverable history. An unchanged compatible restart may resume committed partial inventory/archive evidence subject to the existing checkpoint contract and fresh owner/safety validation. A calibration may resume only its compatible existing recovery checkpoint; incomplete or interrupted sample windows never qualify as contiguous new evidence. Old service positions are not persistent authority. Do not reset previously verified timestamps or compatible profiles on unrelated deferral. Calibration must preserve coverage, manual overrides, correlated release, its own actual contiguous sample evidence/compatible timing context and bounded delayed recovery; a stopped/partial report is not a verified profile. No global complete-inventory prerequisite once the exact candidate cohort and required safety have been established.

#### Event-driven demand and capacity weights

A request arises from an exact unsatisfied obligation, not a poll count. A write/SET and the subsequent reconciliation may produce native events, and the independent source owners may deliver exact observations after a change. Consume events through the existing semantic and source owners; no additional poller, event transport or canonical observation store.

| Event or evidence | Effect on read demand |
| --- | --- |
| Authorized SET submitted, local optimistic state or native notification alone | Does not establish controller success/current observation. Preserve exact P0 live validation and independent readback/recovery. |
| Confirmed exact SET/readback or positive independently sourced equivalent current observation | Commit exact value/quality/time and satisfy matching pending read demand where its source contract permits; only one observation/renewal, no redundant active read. Keep other due members. |
| Change notification without the required value, changed dependency, layout or identity | Invalidate/re-admit only affected applicable scope; read when necessary through its existing intent class. Never treat a notification as a fresh value. |
| Duplicate, delayed, stale, conflicting or wrong-owner event | Deduplicate or reject against the existing exact provenance/version/time; cannot cancel required readback, create freshness, reset age or repeat a mutation. |
| No valid events, lost coverage, ambiguous observation or outage | Existing exact due/expiry/fallback and recovery remain active; no unsupported event-delivery guarantee. |
| Event storm and simultaneous read demand | Coalesce identical exact unsatisfied demand and process new scoped changes; neither event frequency nor newly arriving routine work resets a fair service phase. A truly necessary exact hard obligation still wins. |

Retain the four existing classes P0–P3 (no P4 assumed). Measure their actual share of bus work before choosing any further scheduling weight. A grant count measures service fairness; elapsed bus occupation measures resource consumption. A bounded structural or archive read and a single exact operational read do not have the same cost. For each matched observation window of elapsed time W, attribute each actual grant's occupied duration once to its initiating intent/base class and record its effective class, hard/ordinary status, acquisition, operation, release/recovery, confirmed observations and legal wait separately. Include failed grants and actual recovery occupancy in resource cost; do not double count nested timing, a shared read, event-satisfied work, retries or promoted work as two grants. Independent HTTP/passive receipts and offline export consume no active VBus grant. Required control freshness and independent HTTP coverage remain separate constraints.

- Actual occupied share of class i: B_i / sum(B_0 … B_3), where B_i is attributed occupied time; zero occupied time means the share is undefined, not zero capacity.
- Actual utilization attributable to class i: B_i / W; total utilization is the sum. Distinguish legal cooldown/load/backoff and external unavailability from occupied time.
- Offered demand D_i: sum of estimated **remaining exact** due work cost over the same window, after valid matching event/readback/source reconciliation and deduplication. Estimate costs from comparable actual bounded grants and current transport/contract; include obligatory recovery cost separately. Report D_i / sum(D_0 … D_3) as the offered demand mix, not observed utilization.
- Feasibility: use the existing configured rolling load, actual legal opportunities and mandatory deadlines; account for hard work once and determine whether residual ordinary cost can fit in the remaining legal opportunities. No independent quota, admission bypass or changed limit. If observed costs/coverage are missing, do not invent weights or claim feasibility.

Report normal and edge windows separately, each with the actual base/effective class mix, hard service, outstanding demand, denied reason, actual event-satisfied read demand, oldest age, confirmed/remaining scope and renewal deadline outcomes. The ordinary 1:1:1 grant-phase cadence is a conditional progress rule, **not** a 33/33/33 occupancy budget. Numeric time weights are derived from matched evidence; a fixed time-share policy would require separate evidence and owner decision because it can defeat required safety or fairness.

| State | Expected demand change and measurement |
| --- | --- |
| Warm normal operation | P0 only on explicit actions/recovery; P1 operating renewal and foreground as needed, P2 residual source gaps, P3 finite renewal/capture/calibration. Measure actual event-satisfied P1/P2 demand and ordinary P3 progress. |
| Write/SET burst and dependent events | P0 hard occupancy increases; exact confirmed readback and independent applicable events remove redundant subsequent demand, changed dependencies create only exact new obligations. No automatic replay. |
| HTTP/passive outage or stale measurements | P2 residual demand grows; P1 necessary control restoration may be hard. Recovery arrival reduces only exact equivalent P2. Retain earned P3 under feasible ordinary opportunities. |
| Cold start/reconnect/layout change | Required exact control restoration has precedence; retained static and structural cohorts stay P3 except already specified exact prerequisites. Quantify finite backlog and recovery versus normal renewal separately. |
| Manual backup/engineering read and active calibration/capture | Foreground P1 bounded service and P3 workload rotation coexist with ordinary P1/P2 and hard precedence; measure by actual grant and scope, not job lifetime. |
| Refusal, transport fault, cooldown or insufficient legal capacity | Attribute unsuccessful occupancy and scoped recovery, avoid fake progress. Hard work may consume the residual budget; preserve all exact pending work and report actual limitation, not starvation or an invented weight. |

The event/demand and weight-accounting rules have small symbolic checks and design reasoning, not measured percentages or a claim that the current transport emits any particular event. Independent peer/native tests must demonstrate exact event observation, deduplication, source loss, correlated SET and no replay, targeted invalidation, event storm and measured normal/edge workload costs. Do not remove any required explicit read or qualification criterion merely because an event happened.

#### Measured capacity validation and owner cadence decision (23 December 2026)

**Owner direction / refined proposal:** make ordinary operating renewal **configurable, default 15 seconds** (superseding the interim 10 s proposal and former 5 s provisional ordinary target), with demand-driven, less aggressive active polling. Existing sources already expose `CONF_VBUS_OPERATIONAL_MINIMUM` / `vbus_operational_minimum_seconds` in the per-entry OptionsFlow: current default 0 (Automatic), explicit 5–3600 s. Reuse this exact option and the existing coordinator's measured effective renewal owner; do not resurrect obsolete `operational_refresh_interval`, add a second setting, or alter global `MIN_SCAN_INTERVAL`. A missing/new preference defaults to 15 s; retain explicitly stored valid numeric preferences and explicit 0 Automatic for compatibility. Separate automatic eligibility from the default in the existing option validation/schema (currently the default determines whether 0 is allowed). Automatic retains measured adaptive behavior, with 15 s provisional ordinary fallback when no compatible measured evidence exists; explicit numeric preference remains a lower bound (effective interval = at least that preference and measured feasible interval when available). Report requested/Automatic, effective interval, measured achieved ages and limiting reason separately, never silently overwrite an explicit preference or claim 15 s achieved. A deliberately smaller accepted preference may be infeasible; do not bypass load or safety. No new fixed 15-second full scan, universal freshness extension, HTTP polling/passive receipt TTL change, or relaxation of acquisition/release, necessary exact control safety, P0 verification, grant/load limits or other functional acceptance deadlines. Keep 5 s and 10 s fixed-time age bands for historical comparison, add the 15 s band in the existing measurement harness (retain 30/60 s) and report the configured target; do not rewrite historical results. Existing acceptance assertions explicitly about the old ordinary 5 s target must be aligned with this scoped direction in the owning contract before implementation; all unrelated assertions, safety requirements and functional deadlines remain. Do not mask incomplete work by making its poll interval larger. Reconcile positive exact source/readback events first, skip satisfied scope, retain the oldest still-due obligations and measured cost, and service through the same shared coordinator. Neither an ordinary target expiry alone nor a repeated event resets the fair service cycle.

**Measurements already available.** Independently recomputed from actual peer `grant_trace` rows in the exact predecessor JSON artifacts and the candidate `DEVELOPER_PAIRED_PERFORMANCE` / `DEVELOPER_PERFORMANCE field-paced observation` JSON logs. For each trace, sum `min(end, window_end) - max(start, 0)`; an open end contributes observed occupied time up to window end, but never a completed service receipt. Correlate actual peer grant number with the native operational renewal event (`grant_trace.renewals[].grant_counter`). The 150-second field-paced fixture uses 5 s HTTP polling, 3 s offer delay, 1 s release delay and 0.1 s request delay; it is an isolated controlled peer, not physical site timing. Stable fixture is read-only (no new writes/saves); no class/intent label, per-read occupied time, higher-priority recovery attribution or exact event-cancel ledger is present. Thus the following is an observed **renewal-bearing grant vs other grant** partition, not a strict P0/P1/P2/P3 allocation. A renewal-bearing grant may include static/dependency work; a grant without a renewal event may include incomplete operational work. Do not assign all residual time to P3 or zero to P2/P0.

| Matched run, version / 150 s field-paced window | Grants | Peer occupied s / % elapsed | Renewal-bearing occupied s / share of occupied | Other occupied s / share of occupied | Native age ≤5 s / ≤10 s | Max renewal gap |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| [50928574820 predecessor](https://github.com/npinguin/hass-Deltasol-KM2/actions/runs/50928574820/artifacts/17493996344), 1.3.34 | 8 | 52.10 / 34.73% | 34.21 / 65.65% | 17.89 / 34.35% | 6.09% / 22.76% | 39.36 s |
| [50928574820 candidate](https://github.com/npinguin/hass-Deltasol-KM2/actions/runs/50928574820/job/157220343760), 1.3.36 | 9 | 50.04 / 33.36% | 34.19 / 68.33% | 15.85 / 31.67% | 6.67% / 23.33% | 37.56 s |
| [51159425169 predecessor](https://github.com/npinguin/hass-Deltasol-KM2/actions/runs/51159425169/artifacts/17591630777), 1.3.34 | 8 | 55.22 / 36.81% | 25.58 / 46.33% | 29.64 / 53.67% | 5.83% / 19.17% | 39.50 s |
| [51159425169 candidate](https://github.com/npinguin/hass-Deltasol-KM2/actions/runs/51159425169/job/158007055922), 1.3.36 | 8 | 56.56 / 37.71% | 30.97 / 54.76% | 25.59 / 45.24% | 6.55% / 22.45% | 45.79 s |

All four windows renewed the 13 operational members, none ended unavailable; the fixed-time age denominator is 7,800 property samples per window. All trace grants accounted for, one right-censored grant in each of the last three rows. In the second predecessor window the unfinished grant occupied 6.08 s and matches the full operational lookup signature; including that incomplete work as operational-shaped (not a completed renewal) raises the operational-shaped share to 57.33%. The exact time attribution by intent is still missing. Cross-check sampled peer occupancy respectively 34.50%, 33.17%, 37.00%, 37.67%; do not use accelerated peer sampling as physical timing. In the same run's 65 s accelerated cadence, predecessor 509's 23/40 renewal-bearing grants occupy 0.457/0.580 s (78.77%), candidate 22/40 occupy 0.534/0.781 s (68.32%); radically different pacing and sub-tick grants explain why percent measured in one fixture is not a universal weight.

**Feasibility:** a complete operational-shaped grant in the first matched field-paced pair averaged 8.55 s (56 wire scalar reads, 19 lookups), before separate offer wait and other workload. Repeating that unchanged full grant every 5 s would require 171% occupied time; every 10 s would require 85.5%, and every 15 s would require 57.0% occupied time before P0/P2/P3, cooldown, offers and recovery. This is a cost calculation for that fixed cohort and controlled peer, not a physical SLA or a measured new 15 s configuration. The actual existing 10 s age bands above are only 19.17–23.33%; no exact 15 s age band was recorded, so the 15 s result is a cost projection, not measured achievement. At the existing explicit ordinary load limits of 10/20/30/50%, that same full-cohort cost in isolation requires minimum periods of approximately 85.5/42.8/28.5/17.1 s respectively, even before other work; the configured Automatic policy is not a fixed extra quota. Hence 15 s is a more reasonable configurable default/minimum preference than 5 or 10 s; it cannot establish achieved freshness or make an infeasible full-cohort workload feasible at all configured loads. The remaining 62–67% unoccupied peer-window time is not necessarily legally available. Reduce the offered active scope through exact event reconciliation and valid existing observations, avoid repeat unaffected work, and measure shorter legal successful grants and actual age before concluding that enough capacity exists. Do not weaken mandatory identity, verification or release guards.

**Event reduction and edge evidence.**

| Existing observation | Valid conclusion | Limitation |
| --- | --- | --- |
| [Native HA developer run 50844948060](https://github.com/npinguin/hass-Deltasol-KM2/actions/runs/50844948060/job/156927621763), queued exact missing measurement: recover=False, admissions=[True], one actual scalar read; recover=True, admissions=[False], zero actual scalar reads | Independent fresh HTTP observation before entry removed 100% of this one outstanding P2 read; missing source requires the read. | Not a population-wide read-reduction percentage or class occupancy. In the overlapping already-entered scenario the wire read still occurred; newer usable HTTP won source publication, no retroactive saved grant. |
| Same run: exact re-enabled missing temperature: one child read, zero parent, 0.545 s; independent passive bootstrap 3.44 s with one HTTP poll and stream loss/recovery | Eligible source substitutes and exact fallback are real native effects, not invented freshness. | Elapsed developer peer times, not field bus cost; cannot infer how many recurring requests passive source prevents. |
| First matched 150 s pair: HTTP renewed 9/31 → 11/31; scalar reads 347→329 (-5.19%); second pair: renewed 13/31 → 11/31; reads 376→382 (+1.60%) | Report independently observed source renewal and residual wire work together. | Two different mixes, no controlled causal attribution of total saving to events. Cached polls are not fresh events. |
| Retained field evidence in research §5.3.2: 51/77 matched fields selected by passive in one snapshot, 77/95 matched and selection 14→0 in later evidence; 1.3.34 field interval ~30% own grant occupancy, 1,985 active sessions/50 failures, 54,671 reads | Passive source eligibility is variable, field load and failures are substantive. | Coverage is not read demand or a rate of avoided active grants; no per-priority duration, event correspondence or site-wide capacity estimate. |
| Existing verified SET and post-write source renewal contract; historical confirmed action 13 GETs/5 lookups, ~24.8 s end-to-end, two renewed HTTP sources; uncertain later action ~43.3 s, no replay | P0 cost can be large in edge conditions even when a follow-up source event arrives. Verified result can satisfy matching ordinary demand; local SET event cannot replace mandated independent verification. | Historical individual actions, no matched ordinary read counterfactual or class-level occupied share. Do not derive % time saved from two renewed sources. |
| 509 untimed calibration report: 12 actual 1/4/8/16-property sample sessions, summed sample own occupancy 3.024 s, separately reported whole rolling window 10.612/26.974 s (39.34%) | Quantified specific P3 sample cost; mixed load window is not a class distribution. | Different scope/time denominators; do not divide sample occupancy into whole-window class quotas without matching attribution. |
| 509 cold archive 317→403 grants, 10,331→13,868 scalar reads, 75.96→118.56 s; 511 separate cold pair 295→358 grants, 9,355→12,336 reads, 61.25→84.10 s (+37.31% time). 511 reconnect 144 grants in 90 s, 123 controls still missing despite healthy transport | Edge recovery/background workload costs are substantial; more grants do not prove completion. | Cold/archive elapsed includes mixed workload, waiting/host work; no class attribution. Unchanged functional deadlines still fail. |

**Result / implementation gate.** Partial measured validation: the exact event substitution and observed cost/feasibility failure are established, as are renewal-bearing workload shares under particular controlled windows. Actual four-class weights P0–P3 in normal and edge states are **not identifiable** from the available evidence, and no new fixed numeric reservation is authorized. Do not equate P1-bearing with pure P1, residual with P3, hypothetical event savings with measured cost, or total time not occupied with available quota. Before selecting further time weights or starting runtime changes on that assumption, use existing independent peer/native journeys and current diagnostics to obtain one matched window per warm operation, confirmed SET burst (with equivalent valid readback/source event before versus after demand), missing/recovered HTTP/passive, reconnect/finite retained inventory, capture/calibration competing with routine, and transport fault/overload. For each actual grant require single initiating base/effective intent plus hard/ordinary and boundary timing; for each canceled read require exact previously-due obligation, corresponding valid observation and no wire entry, or record that the grant had already entered. Preserve admitted mixed scope and separately attribute shared cost rather than double counting. Keep fixed-time 5/10/15/30/60 s age and other existing assertions; report P0 verification and required recovery separately. A measurement-only extension of existing harness/evidence, if required, is distinct from runtime implementation and adds no owner/store or governance. Demonstrate feasible configured ordinary demand (default 15 s) and bounded P3 progress under actual legal opportunities; if not, retain explicit **insufficient capacity** and address the workload cost/dependency/event contract top down. No invented percentages and no release qualification.

#### Controlled per-priority load measurements at the 15 s default (23 December 2026)

**Decision: the controlled cost and event measurements close the missing workload attribution for these scenarios, not the native/installation qualification gate.** Ordinary 15 s is the configurable minimum preference defined above, NOT an achieved full-cohort renewal guarantee. There is a demonstrated capacity conflict even with healthy event delivery. Do not start runtime implementation on the assumption that a hard 15 s cadence or fixed class weights are feasible.

**Measurement provenance and boundary.** Measured on the unchanged PR #59 source at `a47514561965270bea7b67aeb2115e47fbc9c647`: actual `RelayParameters.discover`, `set_mode`, `read_configuration_batch`, `load_wait`, `cooldown_remaining` and `vbus.open_passive_vbus` against the independent existing TCP/HTTP peer from `tests/qualify_ha.py` (blob `bc970ffb4b0493f9ab5cdc42903307d1b1fc26d7`, peer definitions through line 2002; parameters blob `488a2eac568d7c71162f47c567fc4527b748f3c3`, VBus blob `68d281a5a32b0b6b23bb2334ce56efc712846b9b`). Isolated loopback, Python 3.12.16; no installed native HA runtime or physical controller. Seed and verify ten existing relay modes before timing, then field-paced peer: 3 s offer, 0.1 s request, 1 s release, existing 1.5 s cooldown, independent HTTP observation every 5 s; explicit 15 s ordinary test-driver preference and existing 3.5 s planning lead. Use independent scripted demand and the proposed three-phase selection in a temporary measurement driver; real socket transactions and peer grant boundaries, not fabricated cost or simulated session duration. Eight 90 s and two 75 s fixed windows: 870 s total, 89 completely finished physical grants, plus separate SET and passive probes. One run per window, not a statistically representative distribution. The driver tags the initiating base/effective intent once, clips actual occupied durations to the window, and gives no successful semantic credit after its end. Refused/uncertain service still costs bus time. Effective promotion does not create another base request. Shares below are fractions of **occupied grant time**, not wall time, queue length, priority quotas, field arrival rates or a guarantee of available bus time. A method can internally consume multiple grants (see finding below), and the test driver renews the whole ten-relay cohort from cohort completion, not the native coordinator's per-property observation deadlines. Consequently this is explicitly a real-wire controlled cost study, not a native execution of the complete architectural protocol. The driver and probes were temporary measurement-only code, not committed runtime/test changes.

| Controlled scenario (window) | Occupied seconds / % of window | P0 s / % occupied | P1 s / % occupied | P2 s / % occupied | P3 s / % occupied | Completed P1 cohorts / largest complete-cohort gap | P3 completed / offered batches |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Normal, fresh HTTP (90 s) | 34.825 / 38.69% | 0 / 0% | 25.442 / 73.06% | 0 / 0% | 9.382 / 26.94% | 4 / 26.94 s | 3/3 |
| Matched missing HTTP (90 s) | 41.613 / 46.24% | 0 / 0% | 25.448 / 61.15% | 6.828 / 16.41% | 9.338 / 22.44% | 4 / 26.31 s | 3/3 |
| Three verified SETs (90 s) | 38.756 / 43.06% | 6.633 / 17.11% | 22.780 / 58.78% | 0 / 0% | 9.343 / 24.11% | 3 / 33.51 s | 3/3 |
| Source outage then recovery (90 s) | 42.910 / 47.68% | 0 / 0% | 25.411 / 59.22% | 3.414 / 7.96% | 14.085 / 32.82% | 4 / 26.91 s | 4/5 |
| Foreground plus inventory/capture/calibration demand (90 s) | 44.383 / 49.31% | 0 / 0% | 23.883 / 53.81% | 0 / 0% | 20.499 / 46.19% | 3 / 36.17 s | 6/16 |
| Uncertain write, owner rejection, refusal (90 s) | 41.459 / 46.07% | 3.913 / 9.44% | 24.088 / 58.10% | 1.705 / 4.11% | 11.754 / 28.35% | 3 / 31.09 s | 3/13 |
| Transport failure/reconnect (75 s) | 35.455 / 47.27% | 0 / 0% | 21.898 / 61.76% | 0 / 0% | 13.557 / 38.24% | 3 / 27.00 s | 4/13 |
| Refusal and one promotion, missing HTTP (75 s) | 31.457 / 41.94% | 0 / 0% | 12.837 / 40.81% | 6.832 / 21.72% | 11.788 / 37.48% | 2 / 45.57 s | 3/13 |
| Explicit 30% load + finite backlog (90 s) | 27.788 / 30.88% | 0 / 0% | 19.050 / 68.55% | 1.705 / 6.14% | 7.033 / 25.31% | 3 / 56.29 s | 2/13 |
| Explicit 50% load + finite backlog (90 s) | 40.260 / 44.73% | 0 / 0% | 25.089 / 62.32% | 3.411 / 8.47% | 11.760 / 29.21% | 3 / 26.29 s | 3/13 |

Rounding may slightly change column totals. Gaps are between completed whole ten-relay cohort renewals, NOT fixed-time property age percentiles, native 13-member operation, complete backlog time, or a worst-case bound; the last unfinished cohort may already be older (e.g. 30.47 s at 50%). P3 offered work is finite explicitly scoped batch demand, not the entire native catalogue; even the calibration-labelled probes are representative scalar samples, not full calibration qualification. At 30% / 50% the existing load wait reached 34.85 / 9.32 s; a 90 s average is NOT evidence that every rolling 60 s load window satisfies its budget, nor that an entire unbounded backlog completes. Existing admission uses actual rolling history and grant estimates. No extra quota or load override is justified.

**Measured service cost** (successful complete single-grant observations; elapsed from API admission includes offer, excludes separate inter-grant cooldown; reads include protocol GETs and lookups are reported separately, not added as extra reads).

| Base intent and scope | Samples | Mean occupied s | Mean elapsed s | Wire reads / lookups |
| --- | ---: | ---: | ---: | ---: |
| P0 verified relay mode SET (one mutation) | 3 | 2.211 | 5.215 | 8 / 3 |
| P0 exact uncertain-write reconciliation (zero mutations) | 1 | 1.705 | 4.708 | 5 / 2 |
| P1 ordinary ten-mode cohort | 28 | 6.359 | 9.364 | 30 / 23 |
| P1 hard ten-control restoration | 2 | 6.365 | 9.371 | 30 / 23 |
| P1 foreground 16 candidates | 1 | 4.729 | 7.733 | 20 / 17 |
| P2 one missing scalar | 11 | 1.707 | 4.711 | 5 / 2 |
| P2 promoted once to effective P1 | 1 | 1.708 | 4.713 | 5 / 2 |
| P3 static four candidates | 15 | 2.312 | 5.317 | 8 / 5 |
| P3 inventory 16 candidates | 11 | 4.734 | 7.738 | 20 / 17 |
| P3 capture 16 candidates | 6 | 4.729 | 7.732 | 20 / 17 |
| P3 representative calibration one scalar | 2 | 1.706 | 4.709 | 5 / 2 |

**Exact event reduction, not speculative read savings.** Matched normal/missing-source windows offered the same routine scope and three static batches. Both completed four P1 cohorts and all three P3 batches. With healthy source 18/18 usable HTTP observations, five artificial due P2 obligations were satisfied by fresh exact source before wire entry, zero active P2 grants; with missing source 0/18 usable, four successful P2 grants (6.828 s occupied), one still due at end. Actual observed total occupancy fell 41.613 → 34.825 s, a difference of 6.788 s (16.3% relative to missing source; 7.55 percentage points of total window); do not say five measured grants were saved. Under source loss through 48 s and recovery seen at the next 50 s HTTP sample, 8/18 observations were usable; two actual P2 grants, three driver-satisfied obligations. This proves conditional, scope-specific reduction and fallback, not an always-zero P2 budget. Due stimulus coalesces while pending and a still-valid observation may satisfy repeated demand; artificial due/canceled counts are not native event counters or measured counterfactual wire costs.

In two separately reset, paired actual SET probes, the confirmed same state and one mutation were held constant. With redundant independent *ordinary* exact read vs reuse of the verified SET result by the test driver:

| Paired SET metric | With extra read | Reuse exact verified result |
| --- | ---: | ---: |
| Actual physical grants | 2 | 1 |
| Wire reads / lookups | 13 / 5 | 8 / 3 |
| Mean grant occupied s | 3.916 | 2.209 |
| Mean elapsed s | 11.423 | 5.213 |

For this exact scope, one entire redundant grant and five wire reads are avoided (1.707 s, 43.6% occupied reduction). The eight reads of required write verification remain; a local SET intent or speculative equal value is not proof. In the 90 s SET scenario three separately defined post-write exact P1 read obligations were satisfied by confirmed results; zero whole ordinary P1 cohorts were canceled. One independent passive probe received its expected exact raw frame and receive timestamp in 0.604 s with zero grants, reads or writes. It establishes zero active cost for that observation, not passive coverage, usable HA entity publication or an installation-wide reduction rate. Only fresh, scope-equivalent observations may remove pending demand; after admission no retroactive cancellation credit. Do not increase HTTP polling or prolong source validity merely to reduce measured active load.

**Edges and architectural implications.** The uncertain-write case produced one physical mutation with unconfirmed release, then a later exact independent read of the intended state, zero mutation replay; wrong owner was rejected with zero grant delta. A refusal consumed a physical grant but no positive semantic service; with recovered source the pending/retry obligation was satisfied, not retroactively made free. The independent persistent-refusal case had one refusal, three positive P2 reads including exactly one promoted retry (1.708 s base P2, effective P1; base share counted once; effective seconds P1 14.544 / P2 5.124). Reconnect produced a hard P1 transport failure then successful restoration read. These exercise specific real transactions under driver-controlled owner/admission, not native owner fencing or exhaustive failure coverage. P3 made some positive progress in every window, all normal batches completed, but contention, reconnect and constrained load left finite backlog; positive progress is not proof of bounded completion or starvation freedom under recurrent faults.

**New grant-boundary gap:** after SET, the current `discover` method invocation actually acquired two physical grants (8.63 s total occupied, 38 reads). A scheduler that accounts for one method call as one service turn violates the one-bounded-grant-per-phase contract; progress and release must be observed at the physical boundary with remaining scope preserved under its original owner. This is independent of increasing the ordinary preference. Do not implement fairness around method calls or hide the second grant in P1. Native integration of the proposed protocol must establish one accounting/decision boundary per real grant, including internal discovery, and the per-property observation deadline owner must remain authoritative; a single cohort timestamp cannot make unobserved properties fresh.

**Capacity decision / closed-form cross-check.** At healthy source, completed ordinary cohorts occurred at approximately 9.38, 36.33, 57.22, 78.09 s: even after P3 backlog drained, ~20.9 s between completions. Existing 3.5 s lead in the test-driver cohort schedule plus ~9.36 s observed service explains overshoot even without competing grants; necessary pre-admission planning is architectural, not a quick adjustment to the lead constant. For the ten-mode cohort alone, 6.359/15 = 42.4% occupied; 9.364 s elapsed + 1.5 s separate cooldown leaves only 4.136 s elapsed per 15 s period. One lower-class scalar needs ~6.211 s including cooldown; four-candidate static ~6.817 s, 16-candidate inventory ~9.238 s. The historical 13-member complete operational-shaped cost of 8.55 s requires 57.0% occupied at 15 s, or at least 17.1 s at an explicit 50% load budget and 28.5 s at 30%, in isolation, before any competing work/offer/cooldown. This rules out a universal strict period on unchanged full-cohort work, even before requiring fairness under sustained lower-class demand. It does not rule out 15 s for a smaller remaining exact scope when valid observations reduce demand and legal capacity permits.

**Required feasibility contract before engineering.** For each controlled window distinguish (a) requested minimum 15 s/explicit/Automatic; (b) per-property last positive observation, remaining exact due scope after source reconciliation, and actual measured age; (c) measured cost of that remaining scope plus bounded offer/release/cooldown and rolling load eligibility; (d) harder P0 and narrowly necessary P1 with existing control safety and deadlines unchanged; (e) oldest fair phase, one actual bounded grant, and eventual positive progress conditional on recurring feasible service opportunities. When offered residual demand exceeds legal supply, expose insufficient capacity and measured effective renewal/limiting reason; preserve owed lower-phase turns, not a strict-priority loop or periodic P1 refill that steals them. No fixed numeric shares, artificial rounding, aggressive extra polling, global freshness extension, load-budget bypass or weakening verification. Do not claim that 15 s is achieved when the observed interval/ages disagree. Choose the smallest existing legal exact scope and distinguish the deadline from the preference; a source event can only discharge its exact obligations. Any guarantee of bounded elapsed completion requires a separately evidenced upper bound on lawful service opportunity and residual workload; a fairness proof in number of opportunities alone is insufficient to imply a time bound.

**Gate remains open / no-go:** the tagged real-wire data quantifies the previously missing controlled four-class workload distribution and the SET/HTTP/passive savings. The installation/native four-class distribution, fixed-time 5/10/15/30/60 s per-property age, native fair phase and ownership/retry/actual-grant invariants under all fault edges, full 13-member and startup/reconnect inventory, calibrated full scope, and existing absolute acceptance deadlines are not certified by this study. Next evidence must use the existing native independent-peer journeys, actual observation/owner/physical-grant boundaries, and measured residual scope, including constrained load, finite backlog and repeated safety/preemption, before asserting a feasible protocol or doing production engineering. A native measurement-only extension is not runtime implementation. Keep the candidate draft; no release qualification or changed acceptance thresholds.
 


#### Physical grant boundary, authoritative ownership and adaptive capacity — structural refinement (23 December 2026)

**Decision and scope.** Resolve scheduling and capacity at the existing owners' boundary, not by larger sleeps, another state flag, separate job scheduler or a fixed time-share. The three-phase/nine-kind fair order, exact functional contracts, one-step read retry and existing safety constraints above remain. This is the normative resolution of the measured gaps, before runtime engineering. Distinguish positive *physical service*, exact *semantic progress*, legal *capacity*, and independently verified *native completion*. None implies the others.

**Source review at `507b976f35efd0f6764a3ce1c51bd24517253405`** (unchanged runtime since the earlier measurement). Existing `custom_components/deltasol/__init__.py` (`912d84be257060661d6461a22629757988c13223`), `parameters.py` (`488a2eac568d7c71162f47c567fc4527b748f3c3`), `deltasolapi.py` (`0d6ec13a74b50d95f23cbb9939076816fcff72f6`) and `vbus.py` (`68d281a5a32b0b6b23bb2334ce56efc712846b9b`) expose these specific seams:

| Current seam | Structural resolution in the same owner |
| --- | --- |
| `RelayParameters.discover` drains `discovery_batches` synchronously; `DeltasolAPI.relay_discovery_batches` already exposes the generator and `refresh_relay_modes` yields between its operations. Some yields are local planning/checkpoints; a callable is not a physical grant. | Existing generator/planner yields an exact next bounded physical plan or a local checkpoint. HA dispatches one actual grant, then consumes its terminal disposition and reselects. Preserve generator/semantic checkpoint or regenerate the exact remaining scope from current observations if superseded. No direct synchronous drain for a native live workload. Offline/isolated direct API use must not compete with native ownership. |
| `RelayParameters._read_only_session` can internally resync after a response-phase transient error and safe release; `refresh_relay_modes.read` also loops retries. `read_configuration_batch` invokes that same internal path for multiple consumers. | Return the first grant outcome and exact unfinished intent to the existing owner; fresh-socket read-only resync is a separately admitted physical attempt. Never carry the old response correlation epoch to the new socket. One bounded read-resync policy, not multiplication of nested retry loops; no hidden second grant, no mutation replay. |
| `RelayParameters.set_mode` and `set_configuration` can intentionally require an independent verification grant (plus uncertain-write reconciliation); the latter currently holds the lock across both sessions and can perform recovery inside its exception path. | One existing logical P0 action retains exact mutation/verification/reconciliation authority across individually accounted physical grants. Do not interleave conflicting work or relax live independent verification to achieve fairness. Preserve the existing action safety transaction and readback order; expose each next grant to the same coordinator. |
| `DeltasolVBusCoordinator` currently uses `_capture_reserved`, `_capture_granted_since_turn`, `_capture_handoff`, `_optional_read_block_reason`, `_calibration_block_reason`, per-call measurement admission, capture/probe callers and phase-specific checks. | Replace contradictory reservation/turn predicates with the single shared selection/disposition; retain intrinsic workload-specific safety predicates (e.g. manual override, applicable calibration profile/coverage). Existing wakeups notify demand/guard changes, never confer an exclusive turn. |
| `parameter_read_slot` waits outside its owner; `run_parameter_job` shields and drains executor work before throwing cancellation. `RelayParameters._session` serializes and may sleep for cooldown; aggregate session counters can include planning, resync, non-acquisition or multiple grants. | Preserve drain and transport serialization. The physical attempt/terminal disposition is observed inside the existing transport boundary, not inferred from aggregate counters or the caller's success. No ordinary sleep or second acquisition under an already-selected grant context. |
| `load_wait` currently uses the last recorded cost, not the cost of the new plan. `_operational_refresh_interval`/lead use completed timing cohorts, but partly derived from aggregate session deltas; the lead remains capped by the previous fixed margin. | Own candidate-specific rolling admission in transport, and per-obligation predicted completion/achieved age in the existing coordinator/observation owner. Keep compatible qualified timing evidence and separation of source time, grant time and cooldown. Never make a scalar sample a whole-cohort capacity estimate. |

**Physical permit and terminal disposition.** What follows is a behavioral contract, not a new public API or persistent scheduler. One live coordinator's current execution context carries the selected exact plan, initiating base/effective class/kind, hard reason if any, current controller and applicable semantic scope/version, action or checkpoint identity if relevant, and a unique one-use physical attempt identity. Bind it under the existing owner immediately before dispatch. The existing transport lock remains the exclusive physical owner; `VBusSession.bus`/acquisition/release is the authority for actual entry and release. A permit authorizes at most one acquisition attempt/one bounded controller grant, not an arbitrary method, generator, TCP connection, calibration run or whole action. Keeping an authenticated socket after a positive release is not holding the bus or a new turn. Direct and raw/diagnostic access must not bypass an active native arbiter: preserve existing mutually exclusive explicit command-only operation and its safety guards; otherwise use the same physical admission. No new access path.

Every attempt returns exactly one terminal disposition through the existing path, even if caller cancellation or exception occurs. It records attempt identity, actual entry (or no entry), response/guard correlation, attempted/member results and versions, mutation dispatch/acknowledgement if any, positive release or unresolved recovery, occupied interval (or censored/unknown), acquisition/operation/release timing, original base/effective/phase. Transport owns this evidence, not a caller's inferred count. Charge actual occupied time once to that base, even on failed work; a planned/deferred/no-entry attempt has no grant occupancy. Unknown release is not a fabricated end timestamp: count observed occupied time, mark censoring and retain physical block until established recovery. A delayed or duplicate receipt cannot credit twice. A planning-only checkpoint has no grant receipt; it may progress the planner, not the bus cursor.

| Terminal situation | Physical admission / fair turn | Semantic owner |
| --- | --- | --- |
| Plan/checkpoint, denial, pre-entry cancel or acquisition without actual entry | No physical service; preserve phase and current demand age; release any local execution lease after safe drain. | No positive timestamp or attempt-of-member unless independently evidenced. |
| Entered ordinary, current correlation and timely positive release (including exact refusal) | One actual charge, one phase and kind advancement in the original live coordinator. | Only current confirmed exact members update; refusal consumes the turn, not positive progress. |
| Entered ordinary followed by same-instance scope supersession/caller cancellation | Safely unwind/drain first; if correlated and positively released, credit original ordinary turn once even if semantic result is no longer applicable. | Reject obsolete affected results and authority; apply only independently valid current evidence without reporting canceled caller success; keep remaining exact request. |
| Entered but ambiguous response, failed/late/unconfirmed release or transport fault | Charge actual occupied evidence, no healthy advancement. Release uncertainty/transport guard blocks unsafe subsequent entry until existing positive recovery. | No fabricated positive outcome. Exact retry/resync remains original intent, separately admitted; bounded suspension/backoff for isolated still-failing member. |
| P0 or narrowly necessary P1 grant, including P0 continuation | Physical charge once, never change the ordinary cursor. | Action/recovery owner verifies only its exact scope; conflicting operations blocked until reconciliation. |
| Late result from an old coordinator/controller instance | Drain old worker and account old physical evidence; never authorize overlapping new lease or advance new cursor. | Reject old-context live publication/timing/promotion; compatible retained historical checkpoint is not live authority. |

**Logical ownership and lifecycle.** Separate the live entry/controller instance from per-scope semantic revision and transport socket epoch. A same-entry/same-controller reconnect, source revision, layout or dependency change does not recreate ordinary cursors; only affected exact contracts lose authority/promotion, and the same compatible remaining members and original ages continue. A true controller replacement/unload drains the old owner, establishes release/recovery and fresh identity, and only then creates a fresh ordinary cycle. A process restart restores existing committed compatible semantic checkpoints (not a grant, cursor, cached authority or pending mutation dispatch). Existing source/semantic owners publish observations by exact identity, quality, provenance and positive observation time; the coordinator never creates a second truth store. Use monotonic time for live spacing/elapsed/rolling load; retain native observation timestamps and provenance for freshness, never reset them on receipt of a duplicate, a clock change, or a method return. For partial observations, member A advances only A's generation; B remains due with its original observation/due time. Independent fresh exact equivalent observation before entry satisfies only its scope; during an entered grant it may win publication but not remove physical charge or grant disposition. A notification alone is not a current value or verified mutation.

A P0 action may need prerequisite/SET/release/independent readback/reconciliation across multiple physical grants. Its action owner retains the original authorization and existing live safety/conflict barrier, not bus ownership across released grants. If the mutation might have been sent, conflicting new actions (including duplicate calls) must not enter until the exact existing independent readback/recovery establishes current authority; prioritize already-dispatched unresolved reconciliation over subsequent conflicting actions. Each continuation is P0 and physically rechecked; no automatic replay after ambiguous response, failed release, cancellation or restart. Preserve persistent Save, packed-word and same-contract checks and existing original-value evidence before mutation. An explicit subsequent new authorized action is not implicit replay; it requires fresh safe context. If independent verification itself cannot enter, report action unresolved, not success. Do not weaken existing action atomicity/non-interference: only genuinely non-conflicting work demonstrably safe before required verification may interleave under the functional contract.

**Capacity-safe fairness.** Selection and transport admission are distinct. At each safe boundary reconcile exact scope; classify hard only from existing necessary control/write/recovery requirements or actual mandatory safety/freshness contract, never ordinary overdue age, fault count, missing HTTP or a queued job alone. If a known required hard latest-start/finish would be violated by a nonpreemptive ordinary grant, ordinary admission must defer or use a smaller already-legal exact closure. A learned mean is not a safe blocking bound: use the existing bounded guard/offer/response/release limits and complete exact dependency closure; if the hard deadline cannot be proved under those limits, expose infeasibility and preserve safety rather than invent a deadline or bypass. Unannounced future hard arrivals are not predictable; guaranteed response requires a separately evidenced worst permitted nonpreemptive blocking time.

An action queued while an ordinary grant waits for an offer wakes the existing reader condition; the existing action demand is rechecked at the final admission point before acquisition. Newly pending shared control recovery also wakes this condition and defers ordinary entry while HTTP is current. When HTTP is unavailable that recovery is not runnable: preserve the existing independently re-identified measurement fallback, and wake the waiter if telemetry returns. Closing the owner likewise wakes an unentered ordinary or hard offer wait before draining lifecycle tasks; hard work is not otherwise preempted by ordinary demand. Such deferral earns no physical service credit and does not consume an unentered read-resync continuation. Hard work or shutdown arriving after admission must wait for release or recovery; a lost acquisition response does not prove ownership. These boundary checks alone do not establish a worst-case blocking bound or future hard-deadline guarantee.

For ordinary candidates use the saved phase/kind/oldest member ordering. A currently invalid, inapplicable, suspended, manual-override-blocked, unsafe, or genuinely non-runnable member is not entitled to block other work; preserve its applicable unresolved semantics and re-admit on meaningful change. Distinguish shared physical wait (cooldown/backoff/recovery/load) from semantic ineligibility. For an otherwise legal bounded owed ordinary plan, protect the next attainable resource opportunity: **do not fill its budget drain with another ordinary grant**. Wait outside the lock and return on existing meaningful wakeups, revalidate the same owed position, or serve hard work. No lifetime reservation or new queue: derive the owed plan again from the unchanged cursor and oldest valid member. When that member becomes satisfied/invalid/suspended, reconsider the next eligible one. If its safe dependency bundle exceeds a physical guard, split only via the existing legal packer at independent semantic boundaries; never split mandatory packed/identity/verification units. If it cannot be admitted at all, report the exact constraint and allow siblings. This constrained work-conservation rule prevents a feasible expensive grant being permanently denied by recurrent cheap grants; ordinary work cannot postpone its own or another earned phase by merely recalculating the candidate selection. Hard work may still exhaust actual supply and a continuously unavailable target is outside the fairness theorem.

An actual completed capture grant may also supply the existing inventory
owner with an exact independent structural selector read, timestamped on
return from that grant, while the same controller, catalogue, layout and
coordinator snapshot remain current. This is not permission to promote an
archived capture or a restored checkpoint to live evidence. Do not split
identity pairs or packed words, substitute an unrelated value, overwrite a
newer live selector, or carry a result across owner/scope supersession.
Reconcile affected selector plans and invalidations before further admission.

For restored weekly controls without live owners, a completed reference
header can plan a later fair turn only when every exact reference is
positive, uncached and timestamped together in the compatible live snapshot.
The eventual weekly property grant independently rereads the complete
reference pool, owner conditions, layout and values. The earlier header is
not negative evidence: a partial scope, refusal or changed reference cannot
establish that another owner is absent.

The current shared-wait integration covers exact bounded measurements selected while HTTP is current, the selected setting members of an exactly replannable operating, static or promoted-static discovery grant, due relay members of the first physical discovery header with a current exact owner, the current capture owner's exact checkpointed batch and the current calibration trial. The existing coordinator retains its ephemeral physical-plan and owner-generation evidence only after a real shared cooldown or budget wait. It narrows measurement and discovery replanning to still-eligible protected generations, checks the selected physical plan, and correlates its members with the dispatched identity before a healthy ordinary receipt consumes the wait. Hard service and unrelated ordinary receipts do not consume it. A member no longer selected by the revalidated plan cannot protect another grant. The header identity does not predict later grants or live registration outcomes. The non-I/O coordinator forecast now prices every currently exact remaining measurement, discovery, capture batch and current calibration trial through those existing owners; opaque or future continuations remain unknown, not zero. This is still conditional on current demand and qualified cost evidence, not a guarantee of future event, grouping or registration outcomes.

Let `H(t)` be occupied seconds of all actual own grant intervals in the existing rolling 60 s load window (including hard work and faults, once). Let `L` be the explicit load fraction, `B=60*L`, `b(g)` the compatible estimated occupied cost for the selected bounded plan. For an ordinary candidate, the earliest legal budget eligibility is the first time at or after legal spacing/transport recovery with `H(t) <= B - min(b(g), B)`. This is the existing admission convention with candidate-specific cost: one grant larger than the configured window budget is admitted only after prior budget drains, not as a claim that the configured number is a strict cap on every actual window. With Automatic load there is no invented fixed percentage; actual calibrated/base spacing, safety and physical availability remain. Preserve existing narrowly necessary hard exceptions; hard cost still increases `H`. Source outage alone does not grant blanket budget bypass to all P2. The current HTTP-failure path's `budgeted=not http_failed` must be classified according to the existing actual safety/recovery obligation, not availability alone; retain mandated exact safety service and report any otherwise infeasible functional deadline. Recheck the real current history, current compatible estimate and guards immediately before each admission; after a grant record actual interval and re-plan, including estimation error. Never guarantee strict rolling actual occupancy from a predicted cost. Projected intervals are diagnostic only and never update the actual observation.

**Adaptive ordinary capacity and per-member cadence — exact procedure.** Keep the existing OptionsFlow preference and owner direction (missing/new 15 s, explicit 0 Automatic and other valid stored preferences retained). Requested minimum target is not a hard full-cohort deadline nor a minimum wire-spacing rule. The current observation owner is authoritative for last positive observation of each property. Use the existing grant packer to determine the exact still-required next renewal closure for applicable properties, after eligible source/reconciliation event substitution. Do not price already satisfied work, count hard and promoted work twice, use linear member-count estimates for guarded/packed plans or treat unknown as zero.

Physical occupancy, ordinary fairness credit, positively completed semantic
members and qualified cost for an exact closure are four distinct results.
Only the existing functional owner can establish member and guard completion;
a healthy physical release alone cannot qualify complete-plan timing. A
partial result preserves its independently verified members and actual
physical cost, without qualifying the uncompleted closure or discarding
compatible evidence for other closures. Unknown future transitions stop only
the affected forecast: they do not prevent an otherwise legal bounded probe or
permanently deny other eligible requests. Replan at the actual disposition.

For a compatible bounded plan, estimate occupied and total admission-to-release service separately from actual comparable samples/profile (keep the existing compatible timing qualification and existing operating timing margin when applicable; apply it once, never stack margins or include intentional idle in measured service). Cost identity includes controller/layout, typed closure and guards, scope/packing, relevant pacing/recovery state; incompatible/unknown costs stay explicitly unqualified. An unqualified plan can still use the existing safe bounded probe/fallback when legal, but cannot certify capacity. Maintain no new persistent timing store.

At a positive ordinary observation, derive the next renewal generation anchored to that property's actual positive observation time (a). Use a finite non-I/O projection of the SAME selection and admission rules on the existing current pending scope/next exact renewal slices, cursor, known hard continuations, legal cooldown and rolling actual history; consider every eligible owed kind encountered on the path to the next exact operating renewal. Already known mandatory earlier work and separate P0 verification grants are included once. The projection uses hypothetical positive outcomes and no speculative future source successes, recursive unknown arrivals or additional unbounded work. Stop when the targeted exact renewal closure completes (or feasibility unknown/blocked); where the cohort spans multiple physical grants, project each eligible slice in fair order and use the finish of each actual member's modeled slice. Use the projected service path's elapsed time (F) (includes offer/acquisition, occupied release, separate cooldown, fair intervening legal work and budget wait) and its total estimated occupied time (B_f). At explicit load, the resource-rate necessary floor for repeating that current workload mix is (B_f/L); at Automatic omit that term. Then:
```text
M = existing explicit requested minimum, or qualified Automatic policy
    (15 s provisional preference only when no compatible measured evidence)
T = max(M, F, B_f/L if explicit load [, existing compatible qualified timing floor])
planned_due = a + T
projected_finish_if_eligible_now = now + F_remaining
eligible for preparatory ordinary service when projected_finish_if_eligible_now >= planned_due
    or once planned_due has arrived; latch the current due obligation and original age
next wake = earliest existing meaningful source/context/guard/target eligibility event
```

The projection at a subsequent boundary is recalculated from *remaining* work and current time (including known hard preemption/rolling wait), but the already-formed planned due time is not moved later on reconsideration. It may be shortened toward the requested minimum if compatible new evidence reduces work and the obligation has not latched; already-latched age/owed position persists until a valid positive observation or affected-contract invalidation. In a subsequent actual positive generation update the plan from the new evidence/current mix; never recompute `now + T` or use aggregate completion of an unrelated property to slide an outstanding deadline. Preparation before target is not permission for a faster recurring cohort poll; coalesce exact outstanding members, never duplicate them; if a candidate's projection has become early and its obligation has not latched, re-evaluate rather than eagerly repeat. An earlier valid exact event can renew its own generation without bus work.

The `operating_projection` diagnostic remains a conditional forecast of the first currently decidable bounded operating slice. It uses the real non-I/O plan, qualified compatible cost, current fair cursor, cooldown and uncensored load history; it reports unknown if preceding eligible work lacks an exact cost or the scope cannot be resolved. An active session leaves current load history unknown until its physical outcome is recorded. For eligible measurements, dispatch and this forecast share the oldest exact bounded semantic plan and physical identity; only a matching controller/layout and two compatible positive receipts qualify its cost. A successful preceding grant's modeled next spacing follows the existing healthy cooldown and long-service broadcast guard. An unknown cost or continuation is never treated as zero; a known prefix can update only the exact members whose modeled slices completed before that unknown work.

The same coordinator projection now drives per-member operating targets. For each exactly projected member, derive its target period from the existing explicit minimum (or the qualified automatic policy), its own projected slice finish, the explicit-load resource floor, and any still-compatible qualified operating timing floor. Anchor the due time to that member's last valid positive observation and make it eligible at `planned_due - its projected remaining finish`. Recompute from remaining work after actual semantic transitions; preserve the original due/age once latched and never move an existing due time later. A shorter compatible forecast may shorten an unlatched target. Automatic uses compatible exact or qualified operating evidence when available; 15 s remains its provisional fallback when neither can price the current work. The configured 15 s default and explicit user preferences remain minimums. Members beyond an unknown cost retain their existing/default target rather than receiving a fabricated forecast. The forecast may include exact current work from every existing ordinary kind and known hard continuation, but does not predict future events, groupings or arrivals. Queued actions or transport recovery without a safe exact continuation keep the affected forecast unknown. It controls ordinary target preparation, not physical admission authority or a hard-deadline guarantee.

For a relay renewal, the exact first physical discovery header can project its
currently owned due relay members even when later setting grants are not yet
decidable. Those members alone receive header-derived targets; unprojected due
members remain counted in `remaining_members` and `projection_complete` stays
false. The header does not imply future registration, grouping, or setting
results.

The existing per-member fallback retains the native observation timestamp and maps a known age to monotonic elapsed time when the generation is formed; live eligibility and ordering do not move with later wall-clock corrections. A future-dated observation has unknown age and a provisional fallback anchored at its first consideration, not a fabricated measured age. Where all selected members have matching observation-anchored targets with known ages, the diagnostic reports the largest projected shortfall; otherwise that shortfall remains unknown. Remaining future members are not projected as though their next grouping were fixed. No runtime latest-start/latest-finish deadline contract is currently supplied by an existing owner. Do not convert native acceptance/watchdog limits or ordinary observation targets into such a contract. If an actual mandatory deadline is introduced by its owner, admission must use a conservative bound for its complete exact dependency closure; absent such a contract, report infeasibility/unknown rather than inventing a deadline or bypassing safety.

The calibration owner previews and applies the same candidate gap without clearing retry or margin-confirmation evidence. A timing sample is valid only when the current physical receipt confirms that this exact candidate was applied after a positively released read-only grant on the same live transport, the current grant itself is healthy and complete, and its measured inter-grant gap satisfies the existing tolerance. The immediately preceding grant need not belong to calibration: its release time is the physical reference from which the current probe enforces the candidate. A write, failed/unconfirmed release, unresolved recovery, missing prior read release, or owner/profile change cannot provide this evidence. Retained reports created under the former stricter consecutive-calibration check remain compatible; a new unmarked or explicitly uncontrolled sample is not timing evidence.

This makes timing measurement a result of each bounded calibration grant, not a reservation of consecutive bus grants. The central P1/P2/P3 cursor, hard-obligation admission, independent physical release and actual occupancy accounting remain unchanged. Fairly interleaved reads therefore do not invalidate a calibration probe whose own receipt proves its exact transport condition; they remain independently served functional work rather than wasted timing samples. Cold commissioning may lack a predecessor for its first probe, while subsequent eligible trials can contribute. If a bounded workload finishes without enough qualified timing evidence, the existing retained-profile, single-retry and delayed-recovery lifecycle applies; unqualified samples never replace a compatible profile, and capture/inventory/operational work retain their ordinary turns.

The cursor's finite projection can target exact members of any ordinary kind using the same phase selection, rolling admission and mandatory-work handling. This is a non-I/O primitive, not evidence that every workload's remaining plans or outcomes are known; an unknown preceding plan stops the projection. The existing coordinator derives exact ordinary plan identities through one owner lookup for shared-wait revalidation and the live forecast. The live diagnostic above still targets only the first decidable operating slice.

If new demand/hard/faults expand after the anchor, projected finish may exceed the anchored target. Retain the due obligation, fairly serve at the next legal opportunity and explicitly report shortfall. `F` and (B_f/L) are current conditional forecasts, not a worst-case certificate or actual installation rates; a finite transient backlog may justify a temporarily higher target, and on the next verified generation the estimate adapts downward when it drains. At unknown/blocked service preserve the 15 s/explicit preference as preference, not predicted capability; give the reason and actual observed age, do not synthesize a finite forecast. Keep actual mandatory safety deadlines, fixed-time freshness evidence and overall functional acceptance deadlines independent of this ordinary schedule. Reuse existing coordinator wake/deadline mechanism and transport eligibility; no extra timer, busy loop, fixed quotas, new scheduler owner, arbitrary gap, or over-aggressive poll to conceal lateness.

**Architecture-level revalidation against measured cost inputs.** Second independent reference-model run; no production code, native HA, new wire transaction or new controller measurement in this step. Reused the ten earlier measured windows' scripted demand and actual single-grant mean costs rounded upward to 0.1 s (occupied/elapsed): ordinary/restore 6.4/9.4, write 2.3/5.3, verification/measurement 1.8/4.8, foreground/inventory/capture 4.8/7.8, static 2.4/5.4, single calibration 1.8/4.8. The replay uses the 16-scalar inventory cost as an explicit proxy for larger calibration samples (not an established bound), assumes one separate verification read for each modeled mutation using the measured exact reconciliation cost (not a measured native fresh-grant split), same 1.5 s healthy guard, illustrative 2 s failure guard and 60 s rolling candidate-cost admission. Script mirrors prior fixture initial static/inventory/capture/calibration batch counts: normal/missing/SET 2/1/0/0; outage 2/2/1/0; contention 4/4/4/4 plus one foreground; others 3/3/3/4. P2 stimulus every 15 s after prior offered demand with coalescing; fresh exact source where available (missing entire noevents/refusal, recovers at 50 s outage/fault/load30/load50), writes at 5/25/48 s SET or 8 s fault, restoration initially fault/reconnect. No real full 13-member profile, property-level cadence, catalog qualification, hard timing bounds or future arrivals known; replay uses the same ten-mode cohort surrogate and fixed planning target per generation, not all per-member observations. A 0.1 s simulation step represents observation time, not a proposed production polling interval. The results are **conditional modeled completion**, not improved live performance measurements.

| Replay scenario | Planned ordinary period range s | P1 complete cohorts / max completed gap s / max target overrun s | P2 positive / source satisfied | Mutation / verification counts | P3 positive/offered in original window | P3 positive/offered in extended 600 s replay |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Normal (90 s) | 15.0–20.2 | 5 / 20.2 / 0.0 | 0 / 6 | 0 / 0 | 3/3 | 3/3 |
| Missing HTTP (90 s) | 17.2–26.5 | 4 / 26.5 / 0.0 | 3 / 0 | 0 / 0 | 3/3 | 3/3 |
| Three SETs (90 s) | 17.8–20.2 | 3 / 44.0 / 26.2 | 0 / 5 | 3 / 3 | 2/3 | 3/3 |
| HTTP loss/recovery (90 s) | 17.8–26.5 | 4 / 26.5 / 0.0 | 2 / 3 | 0 / 0 | 4/5 | 5/5 |
| Foreground + all P3 kinds (90 s) | 17.2–36.4 | 4 / 36.4 / 0.0 | 0 / 5 | 0 / 0 | 4/16 | 16/16 |
| Uncertain write / refusal (90 s) | 20.2–24.1 | 2 / 39.7 / 15.6 | 1 / 2 | 1 / 1 | 3/13 | 13/13 |
| Transport failure/reconnect (75 s) | 17.8–20.2 | 3 / 20.2 / 0.0 | 0 / 4 | 0 / 0 | 2/13 | 13/13 |
| Refusal + promoted retry (75 s) | 24.1–26.5 | 2 / 46.0 / 21.9 | 3 / 0 | 0 / 0 | 3/13 | 13/13 |
| 30% explicit load (90 s) | 35.3–37.3 | 2 / 68.6 / 33.3 | 2 / 3 | 0 / 0 | 2/13 | 13/13 |
| 50% explicit load (90 s) | 24.1–37.1 | 3 / 26.5 / 0.0 | 2 / 3 | 0 / 0 | 3/13 | 13/13 |

All ten original windows showed P3 positive progress; all 10 modified finite-backlog 600 s replays drained the offered P3 batches while ordinary renewal continued. The extension tests finite model backlog drainage, **not an alteration of existing native acceptance deadlines**. Normal replay reduces to a 15.0 s plan when residual background demand drains. Unannounced hard SETs, promotion, and budget history cause actual modeled overruns (up to 33.3 s here); the estimator reports insufficiency rather than sliding deadlines, reclassifying overdue ordinary work as hard, or denying owed lower phases. At 30% explicit load it correctly refuses a universal 15 s guarantee. The protected-drain counterexample used a 17 s occupied interval [0,17] and a 30% rolling budget: a 0.5 s ordinary grant is eligible at t=17, but a 6.4 s owed grant cannot enter until approximately t=65.4. Repeated cheap grants could consume that opportunity indefinitely; waiting on its unchanged owed phase leaves a real legal opening. Oversize grant waits for zero prior occupancy. Hard preemption remains possible and changes the forecast.

Independent finite selection graph: 72 cursors, all 512 eligibility masks; across nine continuously eligible targets, 165,888 target-bearing transitions, no target-avoiding cycle; maximum 9/6/12 positive released ordinary grants respectively. Enumerated 7,064,064 admissible symbolic combinations of nonempty eligible masks, cursor and receipt flags (entry, release, correlation, instance, scope, hard, duplicate, cancellation; impossible release-without-entry removed). These are exhaustive truth-table checks for the modeled boundary classification, **not** tests of actual transport races. Separate 22 focused small model checks exercised: one lease / no nested grant / terminal idempotence; pre-entry stale owner / same-instance supersession / unrelated scope age; controller replacement / old instance receipt cannot change new cursor; release fault blocks next physical lease until positive recovery; response ambiguity separate admitted retry on fresh epoch; cancellation drains worker before releasing; hard continuation doesn't reset phase; exact source, stale/repeated events, independent member clock; mutation once, uncertain conflict barrier, no success from local notification; refusal advances actual ordinary service but not semantic success; capacity wait cannot be consumed by smaller ordinary grants; fixed target not slid by reevaluation / partial progress; known hard deadline: ordinary non-preemptive grant may start only if proven worst-case safe; repeated hard / zero supply preserves owed cursor and pending age, capacity limitation not fairness credit; transport-only reconnect preserves same-instance obligations, replacement invalidates authority but retains compatible history only; candidate guard versus budget: only non-runnable scope skipped; owed load-blocked feasible retains turn; calibration sample interruption cannot qualify, previous compatible profile intact; manual override blocks calibration only, exact unrelated runnable scope stays eligible; cold start unknown cost never treated as zero / no fabricated feasibility; finite cohort attempt != completion, resume checkpoint without re-reading confirmed unrelated members; retry one step, deferral no expenditure, no retry escalation on repeated refusals; event storm coalesces exact key, no grant or reset, before versus after entry; packing dependency bundle and scope-local publication cannot split mandatory safety unit. The no-starvation result is conditional on target eligibility and recurring actual legal healthy ordinary service; repeated hard preemption or global failure may leave zero such opportunities. Bounded *elapsed* completion additionally requires compatible evidenced grant/arrival/availability bounds, not merely a finite number of grant opportunities.

**Gate and top-down engineering order.** The protocol now specifies a single physical service unit, continuation and semantic authority, protected legal capacity and anchored adaptive planning. The dry replay covers the ten measured scenarios and distinct safety/ownership/resilience edge rules, including the negative 15 s/true-overload result. This is a closed design rationale, not native release evidence or proof that all installation workloads meet deadlines. Do not start with the polling constant or the capture flags: (1) existing transport/entry path must emit a one-grant disposition and prohibit nested/opaque acquisition; (2) existing coordinator must own the single selection and receipt/continuation, drain cancellation, and existing action owner must preserve exact multi-grant P0 verification/conflict semantics; (3) attach existing planners, capture/calibration/recovery owners and source generation reconciliation, removing competing admission decisions; (4) implement candidate-cost admission and anchored per-member adaptive forecast in existing owners; (5) validate unchanged independent peer/native journeys against real physical grant counts, exact current results and fixed-time ages, using event-loss/recovery, hard deadlines, all kind competition, large-grant load drain, cancellation/late owner/receipt, uncertainty, read-resync, partial restart, full native operating/inventory/capture/calibration and mandatory guards. Do not treat the model as evidence to weaken previous deadlines or declare DEV/STABLE. Any known infeasible existing mandatory functional deadline remains a blocker to resolve at the appropriate owner/contract, not a timeout extension. Physical/site qualification remains separate. Only documentation changed in this refinement.


#### Protocol design validation (23 December 2026)

This is architecture-level validation, not a native acceptance run. The independent finite symbolic model represents the three phase positions and the cyclic kind positions (3 × 3 × 2 × 4 = 72 cursor states) across all 512 eligibility masks. Check selection and work conservation for all 36,864 combinations; check 184,320 hard-preemption/global-guard cases; for each of the nine target kinds enumerate all 165,888 transitions with the target continuously eligible and arbitrary eligibility changes of the other kinds. Remove target-service edges from each transition graph: no remaining cycle exists, and the maximum paths to target service are 9 / 6 / 12 ordinary grants for the respective phases. Twenty-nine separate lifecycle, cohort, source, ordering and event-accounting checks cover the following contract outcomes. Nine additional small contract checks cover distinct attempted/reconciled predicates, affected-scope invalidation, partial restart, freshness ordering, oldest-first progress, calibration stop, zero-capacity preservation, isolated suspension and occupancy attribution. Six further small checks cover fresh exact event demand satisfaction, local SET versus exact verification, stale/wrong-owner events, scoped change invalidation, duplicate-event coalescing and base/effective occupancy accounting. The model uses symbolic legal released grant opportunities and exact outcomes, not implementation flags or real clocks, VBus frames, physical capacity, checkpoint storage or HA entities. It does not prove wall-clock renewal, all per-property backlog behavior or native resilience. Validate actual admission, exact grants, source freshness and terminal outcomes independently in DEV before qualification; do not replace the required peer and HA evidence with a model.

#### Exact-head qualification hold (26 December 2026)

Exact PR head `000cfd2181d24a20750204857a8780a147f3e8e0` passed source,
Ruff, frontend, HACS, Hassfest, exact package/build, packaged upgrade archive
and restoration in run `51990757929`. This run did not rerun
`smoke-archive-stored`; the failure in run `51988756238` still requires
independent requalification. The earlier native-archive PASS claim was
incorrect.

The same run held at `smoke-communication-prepare`: 320 of 597 candidates
were scanned in 41.0 seconds under 63 healthy P3 grants. No sampled
budget/cooldown wait or transport failure was recorded in that snapshot.
The existing 60-second acceptance timeout was reached before the capture
completed. No timeout, retry, priority or acceptance limit was changed.
The remaining communication-completion and comparative-performance gates
remain HOLD. This is not a GO or a physical infeasibility finding.

**Continuation diagnosis.** `RelayDiscovery` owns the current hardware
evidence; the coordinator owns the inventory cohort boundary and its bounded
continuation. For a compatible controller/profile/changeset, completion
requires the current cohort's module observations, output roles and applicable
verified-catalogue input roles to have been attempted without retained cached
hardware. A refusal is an attempted observation, not a positive capability or
write authority. `hardware_pending == false` with no compatible owner is not
proof that hardware was discovered.

The earlier native archive trace showed hardware complete at 30–136 seconds
but pending again after the HA task drain. Source reproduction identified a
settled scan being given a fresh cutoff during every planning evaluation,
creating another rotation before its configured interval. The continuation
retains an active cohort's original cutoff and starts a new cutoff only for a
genuinely due rotation. It also removes the broad incomplete-inventory
presentation suppression introduced in `000cfd2`; the existing scoped
progress coalescing remains, while incomplete/failure evidence is publishable.
These corrections require native requalification; the trace alone is not a
successful `smoke-archive-stored` result.

An isolated native communication reproduction of `b0104cd` also failed the
unchanged 60-second watchdog. A separate instrumented diagnostic observed
two concurrent loads of the same catalogue, an 11.858-second wait for
automatic capture startup, and 1,689 ordinary request projections consuming
11.704 seconds of event-loop thread CPU. Inclusive timings overlap and are
not additive. This is not evidence that the hardware scan alone caused the
capture timeout. The existing catalogue owner now serializes acquisition and
reuses its verified result; capture's fair selection is rechecked under the
existing owner slot rather than repeatedly planned before acquiring it.
Native end-to-end timing, exact workload completion and independent CI remain
required.

On the subsequent uninstrumented local candidate, the same watchdog still
expired: the last sample was 448/597 after 51.0 seconds of capture observation,
with 86 released peer grants and 30.2 seconds of peer occupancy. A separate
instrumented run measured 7.456 seconds waiting for automatic capture startup,
8.127 seconds of event-loop CPU in 742 operating projections, 6.344 seconds in
97 coordinator listener notifications, and 14.538 seconds of cumulative
100-ms sampler lateness. These measurements overlap, include test-peer and HA
work, and are not an additive wall-clock decomposition. No sampled budget or
cooldown wait explains the remaining time. Qualified projection now stops
planning archive batches after its first unknown-cost grant, exactly where the
existing projection must stop; this alone has not established a watchdog PASS.
When the first operating target has no qualified cost and there is no hard
work or shared wait, the projection likewise validates the unknown outcome
without planning unrelated competing grants. A later instrumented run measured
1.484 seconds of inventory projection CPU in 208 calls, versus 5.224 seconds
in 742 calls before that change. A subsequent uninstrumented run still expired
at 460/597 in its last 51.3-second capture sample; independent qualification
remains open. A diagnostic wire trace contained 2,157 responses at 852 distinct
16-bit indices and 416 lookups at 99 distinct hashes. Repeated indices or hashes
alone do not establish redundant reads: subindices, owner, freshness, layout
verification and calibration attempts must be distinguished before reuse.
A separate diagnostic observed 294 repeated read indices within individual
grants and no repeated lookup hashes within a grant; the mandatory before/after
changeset checks are among the possible repeated reads, so these counts do not
by themselves justify omitting a physical request.

A later instrumented run confirmed matching controller, changeset and catalogue
identity for the live selector snapshot and the capture. At its timeout, none
of the remaining capture candidates had an exact fresh non-cached selector
observation after capture start. That result does not prove that all repeated
wire indices are necessary, but it does not support substituting those
remaining capture reads with selector evidence. Another trace found nine
remaining candidates with a matching dated live scalar control observation,
none in the next batch; this count is not proof of safe capture substitution,
which also requires capture ordering, packed-word and ownership semantics.
A native report profile showed
repeated static actor-contract traversal; those immutable profile contracts are
now indexed without caching live observations. Catalogue binding also reuses
the sensitivity classification of each exact definition only within the same
synchronous profile compilation. A local CPython profile of catalogue loading
and binding decreased from 4.251 to 2.384 seconds under profiling; this is not
a native wall-clock acceptance measurement.

The subsequent uninstrumented native communication test still reached its
unchanged 60-second watchdog. Its last sample was 460/597 after 51.4 seconds
of capture observation, with 89 released peer grants and 31.8 seconds of peer
occupancy. The receipt sample included 30 inventory, 30 capture and 24
calibration grants; no sampled budget or cooldown wait or transport failure
explained the remaining time. The manual communication action requests both
HTTP and VBus recalibration on their existing independent owners, so these
grants cannot be dismissed as duplicate work without further evidence. These
overlapping measurements still do not provide a complete wall-clock
decomposition or establish a runtime or physical feasibility limit.

Listener-level profiling also exposed repeated use of the deprecated
multi-entry Home Assistant device registry property during native publication.
Healthy single-grant ordinary updates reuse the existing exact unchanged-control
filter for their final native listener publication, not only intermediate
progress. The context requires the same current controller, profile and
changeset, is consumed by that one dispatch, and does not suppress renewed or
changed controls, failed sources, module recovery or the final inventory
publication. Native publication-cost and completion evidence remain required.
For the owner-authorized 1.3.36 TEST candidate only, the native inventory
preparation before telemetry/Recorder measurement may take at most 600 seconds.
Its performance target remains 240 seconds. Report actual elapsed time and any
target overrun as a known TEST limitation; keep full inventory and actual
Recorder assertions, runtime deadlines, fairness, ownership and safety intact.
The exclusive-owner filter now uses the current single-entry API where
available, retaining the multi-entry check for older HA and restored composite
devices. Local tests include actual HA 2025.5 and 2026.12 registry objects,
including exclusion of shared legacy ownership. A subsequent uninstrumented
communication test still reached the same watchdog; its last sample was
477/597 after 51.3 seconds of capture observation, with 99 peer grants and
35.9 seconds of peer occupancy. This is diagnostic progress, not a PASS.

A separate instrumented trace partitioned 54.474 seconds of capture
observation by precedence: 37.688 seconds with the loopback peer occupied,
2.984 seconds in native listener publication outside that occupancy, 5.682
seconds in fair planning outside both, 0.107 seconds in capture application,
0.016 seconds in checkpoint waiting, 6.088 seconds within the enclosing
physical-grant calls outside the preceding categories, and 1.909 seconds
otherwise unattributed. The partition assigns overlaps to the first listed
category; enclosing-grant time includes setup and scheduling, not just wire
traffic, and checkpoint time is not total storage latency. It excludes
automatic capture preparation before observation and uses diagnostic
instrumentation, not acceptance timing. It therefore narrows the unexplained
interval without proving its causes or a physical limit.

Fair-planning profiling found repeated traversal of the same static bound
profile to enumerate capture-hint names. Those names are now derived once per
exact profile/catalogue binding; capture values and their precedence remain
live and are not cached. The subsequent uninstrumented native communication
test still reached the unchanged watchdog, with its last sample at 477/597 in
51.3 seconds of capture observation. The required correction and native
qualification therefore remain open.

The local stored-archive diagnostic completed the 597-candidate synthetic
capture and full inventory in 72.280 seconds with 189 controls, followed by
zero steady-state inventory grants. Its dependency journeys passed, but the
scenario then failed because that isolated run had no browser; it is not a
`smoke-archive-stored` PASS. A subsequent local run with an isolated Chromium
and controlled loopback peer passed the complete `smoke-archive-stored`
scenario: 597/597 capture candidates, full inventory in 70.843 seconds with
189 controls, zero steady-state inventory grants, dependency journeys, native
browser and durable inventory. This is local candidate evidence, not an
independent CI result; the final candidate still requires the scenario.
For the deliberately filtered synthetic capture,
the native backup report found 7,493 required records / 8,214 words: 475
readable records, 7,015 unscanned, one incomplete packed record and two
protected records, with 507 words observed. Even assuming current identity,
`recovery_set_complete` is false. These fixture figures neither establish
real-site coverage nor prove a restorable SET.

The local source suites for parameters, discovery, native status, grant
protocol, packaged workflow and backup ran 720 tests: 719 passed and one
skipped because the
private native SET input was unavailable. Format and lint passed on the
changed Python files with F402 excluded; the F402 finding in
`tests/test_parameters.py` is also present at `b0104cd`.

Local experiments reduced projection and catalogue classification CPU, but
did not close the native communication watchdog. The projection shortcut,
ASCII classification and smaller hint-intersection experiments were reverted;
their local observations do not establish end-to-end acceptance. In the last
combined trial the last sample was 557/597 at 56.0 seconds of capture
observation, followed by the unchanged 60-second timeout. This sample is not
the result at the deadline, and the synthetic peer is not a calibrated
physical-site capacity model.

Another instrumented run assigned 57.875 seconds of capture observation by
exclusive precedence: 41.776 seconds of peer occupancy, 5.684 seconds of
peer-offer delay, 3.737 seconds of fair planning, 3.597 seconds of native
publication, 1.262 seconds in executor work or its enclosing call, 0.104
seconds applying capture results, 0.027 seconds of checkpoint waiting, 0.033
seconds in the remaining enclosing physical-grant calls and 1.654 seconds
otherwise unattributed. These categories allocate overlapping intervals by
precedence; peer occupancy is not proof of unavoidable wire latency, and
checkpoint waiting is not total storage cost. Capture observation excludes
onboarding and capture preparation. This instrumented run also timed out and
cannot establish the outcome or full wall time of an uninstrumented run.

The same native contention workload produced two complete calibration
reports of 12 grants each, with no usable timing samples. Timing is accepted
only when the preceding physical session was the previous calibration
probe. A continuously eligible competing ordinary kind receives turns under
the existing grant rotation, so calibration cannot obtain adjacent physical
sessions while that competition persists. This is a conditional progress
conflict, not proof that the 60-second watchdog is physically infeasible:
finite competing work may finish. Resolving it requires an explicitly
justified timing-evidence and fairness contract, not treating grant
occupancy as qualified timing or silently relaxing either invariant.
Index overlap between capture and inventory alone is not evidence that the
same observations may replace one another.

An instrumented live-capture reconciliation prototype accepted exact
independent structural observations into the current selector owner. Its
last sample recorded 34 calls, 15 changed snapshots and 61 dated selector
members; this demonstrates reconciliation, not 61 avoided physical grants.
The same trial still reached the unchanged communication watchdog, with its
last sample at 473/597 after 51.2 seconds of capture observation. Subsequent
catalogue, sensitive-index and value-range guards were covered by local source
tests but were not present in that native trial. The trial does not qualify
the current worktree or establish an end-to-end speedup.

On the later guarded worktree, the local isolated `smoke-archive-stored`
scenario passed with its existing watchdogs, a matching stored checkpoint,
Chromium and a controlled loopback peer: manual capture 597/597, full inventory
43.589 seconds with 189 controls, zero continuation grants, dependency journeys,
browser and durable inventory. This is not an independent CI result, packaged
artifact qualification or evidence that the communication watchdog passed.
An uninstrumented `smoke-communication-prepare` on the same product code
still reached its unchanged watchdog; the last sample was 473/597 after
51.7 seconds of capture observation, not the final value at the deadline.
The focused parameter, discovery, grant and backup suites ran 606 tests:
605 passed and one private-SET case was skipped. Ruff passed with the
pre-existing F402 excluded.

On the subsequent local worktree based on `c819586`, a restored weekly
property without owners reproduced a no-progress loop: a fair turn completed
the 75-reference header, but the next turn repeated that header instead of
reaching the property grant. The header is now reusable for planning only;
the property grant still independently verifies the full reference pool.
The regression fails without this change and checks changed owners, refusal,
partial scope and stale or mismatched header evidence.

The original clean native cold and restored performance phases passed with
this worktree and a controlled loopback peer, not an independently packaged
artifact. In the restored phase, full inventory was 35.771 seconds and 206
grants, with 189 native configuration controls. Retained-connection recovery
used 104 grants in 16.80 seconds; reconnect used 81 grants. The preceding
`c819586` local restored run used 279 inventory grants, 369 retained-recovery
grants in 61.20 seconds and 210 reconnect grants. These are isolated
measurements, not physical-site or final-candidate qualification.
The existing paired-comparison assertions also passed against the previously
verified 1.3.34 release in both phases, with the same 13-control cadence
cohort. Cold archive time was 208.303 versus 37.044 seconds, while
capture-ready was slower at 17.307 versus 21.308 seconds and included
concurrent work. Restored archive time was 168.988 versus 35.773 seconds.
The selected maximum cadence gap was 3.205 versus 13.595 seconds; the
candidate uses the configured 15-second default, unlike the predecessor's
5-second target. Field-paced maximum gap was 45.407 versus 59.851 seconds,
with 11 versus 10 HTTP renewals. These measurements do not establish physical
site acceptance or isolate capture-only costs.

The unchanged local `smoke-communication-prepare` still timed out on this
worktree. Its last sample was 473/597 at 51.1 seconds of capture observation,
with 99 released peer grants; this is not the final deadline count. Thus
weekly-header recovery was a real separate problem, but has not resolved the
communication watchdog. Independent `smoke-archive-stored`, full Development
Acceptance and complete SET recoverability remain unproven.

Native physical and logical registry lookups use all matching claims when
the HA registry supports that API, and retain the existing lookup on older
HA. Ambiguous local or foreign claims cannot become a unique owner. These
source and focused regression results do not replace native lifecycle and
registry qualification on the final candidate.

For this unpublished candidate the existing full Developer Acceptance route
is the Draft title transition from `test: DeltaSol 1.3.36 UPGRADE-ARCHIVE` to
`release: DeltaSol 1.3.36 TEST` after code completion. The separate
`qualify: DeltaSol 1.3.36` route requires an already published TEST and its
tag. The title selects qualification; exact evidence, final review/GO and the
existing publication workflow remain separate release gates.

### Local communication-prepare result — 27 December 2026

After the exact compound-parent reduction, the packaged
`smoke-communication-prepare` scenario passed on the current 1.3.36 worktree
with the existing 60-second watchdog unchanged: 597/597 candidate records
processed in 49.40 seconds. The interval comprised 2.19 seconds to finish
auto-start and 47.2 seconds observed through capture completion. The native
options flow and untimed manual HTTP recalibration negative case also passed;
no peer writes, saves or bulk saves occurred.

The aligned peer trace and coordinator ledger both report 94 terminal physical
grants with no receipt gaps: 38 inventory, 38 capture, 12 calibration and 6
operating grants. All 94 were healthy, with no transport failures or release
recoveries. At 15.2 seconds, all 11 observed calibration samples were valid;
the completed run had applied its profile by 20.4 seconds while the other
owners continued.
Measured grant occupancy was 36.240 seconds, operation time 30.243 seconds and
sum of session phases 41.410 seconds. The observer sampled 6.51 seconds of
`ordinary_grant_owed` wait at its last progress report; budget and cooldown
wait were zero. These counters have different sampling boundaries and are not
additive wall-clock partitions.

The local capture watchdog records its total and grant/response phases, but
does not separately time coordinator refresh, checkpointing, HA state
publication or event-loop work. No unmeasured remainder is attributed to
those phases. This controlled-peer run is not physical-site evidence or the
independent CI artifact. Its temporary ZIP was built from the current tracked
integration bytes and passed `verify_qualified_package.py` (local SHA-256
`d110692b93bfd4d04432d8d12992a4da06d9e326aef71ad02cf05c3a40108eae`); CI
must still build and qualify the official candidate package.

The abstract parent remains a `not_resolved` candidate when exact selector and
typed-child evidence derives the operational value; this pass does not claim a
direct parent read or a fully restorable SET backup. Independent
`smoke-archive-stored`, full Development Acceptance, complete SET
recoverability and physical/site acceptance remain open.

| Scenario family | Protocol result / invariant |
| --- | --- |
| Every combination of runnable kinds; all kinds continually due; arbitrary new ordinary arrivals | Work-conserving selection; all continuously eligible kinds served within conditional bounds; no starvation cycle; empty phases skipped. |
| P0 or necessary exact P1 interrupts queued/held routine work | At next legal boundary hard obligation wins; existing ordinary phase preserved; held grant safely released first. |
| P2 has actually been served, another ordinary P2 is pending; P3 capture/calibration competing | Shared disposition admits next fair P3 kind; no fresh duplicate P2 reservation. An eligible hard obligation still wins; a blocked capture does not block eligible calibration. |
| Guard/cooldown/load, candidate-specific deferral, cancellation before entry | No unauthorized selection; preserve age, checkpoint and promotion; no grant credit; other feasible requests considered. |
| Actual correlated first refusal, later refusal, unresolved lookup, broad job | Exact eligible P2/P3 first refusal earns only one step; actual retry consumes it; no implicit promotion to P0 or whole job. Unattempted/unresolved lookup does not qualify. |
| Transport fault, acquisition or release uncertainty | No healthy service credit or fabricated progress; measured fault and existing scoped recovery. |
| Owner/layout change while waiting or held, late result | Old-context promotion and authority invalidated, stale semantic commit rejected; release/recovery is still required. |
| Fresh exact independently verified source observation arrives | Cancel equivalent outstanding P2 without fictitious VBus service or overwrite of newer evidence. |
| Partial result, success, interruption and restart | Only confirmed current results advance checkpoint; partial is not whole-task completion; exact compatible committed evidence resumes; fresh authority required. |
| Uncertain mutation followed by repeat request and exact recovery | Mutation is not replayed; only independent exact verified reconciliation can conclude action. |
| Calibration safety, failed-object isolation, durable inventory/capture completion and true overload | Contract reasoning: distinguish request-specific from shared physical guards, exact completed from unresolved scope, actual compatible samples from stopped reports, and no-capacity from starvation. These require independent native fault, restart, source, full-cohort and timing evidence; the symbolic scheduler alone cannot establish them. |

#### Engineering and native acceptance

Implement from the existing admission/execution owner outward: reconcile exact intent and current source demand once; select legal hard/fair ordinary grant; consistently propagate actual service and applicable result; attach existing workload checkpoints and completion; then verify the unchanged native user journeys through independent TCP/HTTP peer observations. Replace contradictory local scheduling decisions rather than introducing more flags. Direct source invariant tests and independent design checks supplement, not substitute for black-box proof.

Test actual peer grants and native state for early and late P0, sustained feasible P1/P2/P3 including new demand, every P3 kind, foreground/manual backup, first exact refusal and repeated refusal, permanent non-runnable members with available siblings, pending/held cancellations, transport/acquisition and release faults, owner/layout and HTTP/passive source changes, compatible restart with incomplete archive, unknown versus positively disproved applicability, full cohort and capture completion, unsafe and degraded calibration including manual override, and insufficient configured load/physical capacity. Observe exact scope, verified source/time, no repeated mutation, previous confirmed checkpoint and terminal native outcomes. Preserve all existing acceptance assertions, required safety/freshness, configured load and individual deadlines except for the explicitly owner-approved ordinary operating target and its directly related assertion specified above. A model or passing source checks do not qualify a release; native failures still require resolution in DEV. Physical/STABLE evidence remains separate under the existing acceptance contract.

No runtime or acceptance workflow changes are included here.
