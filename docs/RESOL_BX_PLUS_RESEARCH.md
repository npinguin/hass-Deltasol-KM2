# RESOL DeltaSol BX Plus — interoperability research and integration architecture

**Research baseline:** RPT 2.02 / DeltaSol BX Plus firmware 2.08 · 28 November 2026  
**Status:** Whole-stack investigation in progress; static findings recorded, implementation and runtime qualification incomplete.  
**Historical research baseline:** [cc2ed482](https://github.com/npinguin/hass-Deltasol-KM2/commit/cc2ed482bf9e0183343bf94c4383e7593bb81a85) · [configuration scope #10](https://github.com/npinguin/hass-Deltasol-KM2/issues/10) · [development PR #18](https://github.com/npinguin/hass-Deltasol-KM2/pull/18).  
**Current architecture direction (29 November 2026):** published [1.2.19 TEST](https://github.com/npinguin/hass-Deltasol-KM2/releases/tag/1.2.19) is the baseline; [1.2.20 development, issue #19 / PR #22](https://github.com/npinguin/hass-Deltasol-KM2/pull/22#issuecomment-7263279154) is the active batch. Section 5 describes the target; the original research evidence and historical implementation plan remain below.

## 1. Why this research matters

The original Home Assistant integration provides valuable access to RESOL telemetry through gateways such as the KM2. Reading measurements is not the same problem as understanding the configuration of the controller behind that gateway. A temperature, relay state or parameter name does not establish which equipment is installed, whether a setting is meaningful, whether it can be changed or whether a change survives a restart.

The goal of this work is a complete, maintainable configuration and operational integration for the supported BX Plus controller, rather than a collection of individually reverse-engineered controls. An owner should be able to discover the actual controller and modules, inspect their real settings and adjust supported operating parameters through native Home Assistant controls. An engineer should be able to understand unavailable capabilities, validate changes and diagnose communication failures. The controller remains responsible for autonomous operation and safety.

To get there, we investigated the entire relevant RESOL RPT-to-controller stack: the Windows installer, Java application, controller import package, menu/type definitions, native firmware-model DLL, parameter addressing, offline SET files, VBus commands and storage lifecycle. This is interoperability research at controller-system level, not merely a packet capture or a list of register addresses. It is also not a claim that every firmware routine, conditional function or physical behavior has been verified.

The upstream proposal is to reuse the existing integration and extend it with a coherent, evidence-driven configuration engine. No second application, Windows runtime, vendor DLL dependency or replacement control system is required in Home Assistant.

## 2. Research sources and method

We used three complementary kinds of evidence:

| Source | What it can establish | What it cannot establish alone |
| --- | --- | --- |
| RPT 2.02 application and BX Plus 2.08 import package | Vendor-side structure, parameter types, selection logic, native encoding and command implementation | Behavior of every deployed controller or physical persistence |
| Two genuine controller SET exports, before and after a timer configuration change | Actual storage records and differences produced by the native configuration workflow | Live VBus acknowledgement, safe write access or physical power-cycle retention |
| Existing integration, upstream protocol references and earlier field diagnostics | Current implementation, protocol conventions, actual communication symptoms and regressions | A successful end-to-end qualification of the new candidate |

The installer was extracted offline without executing it. Java bytecode and the native DLL were inspected statically; XML definitions and binary tables were compared systematically, and both SET files were parsed and compared. Native entry points and relative virtual addresses (RVAs) are recorded in the technical appendix for reproducibility. No vendor source code, binaries, private configuration files, credentials or site values are included in this document or proposed for distribution.

Evidence terminology used throughout:

- **Static verified:** a relationship is demonstrated in the examined binary, XML or file data.
- **Observed:** an actual capture or export contains the stated evidence.
- **Inferred:** a plausible interpretation still needs independent confirmation.
- **Qualified:** the implemented behavior has passed its relevant runtime acceptance test. Source tests and simulated peer behavior do not by themselves establish physical behavior.

The firmware package examined here has the same controller address and changeset as the package currently pinned by the integration, but a different archive digest. Member-level equivalence must be established before promoting the new binary findings to the existing registered catalogue trust boundary. A matching changeset is not a substitute for verifying the source.

## 3. How RESOL RPT actually works

RPT is more than a graphical editor. It loads a controller-specific package that combines a declarative description with a native implementation of the controller's parameter model. The native model is used to interpret and transfer configuration, while the Java layer manages the menu, selection and communication workflow.

```mermaid
flowchart TD
    UI["RPT Java application / configuration UI"]
    DESC["Controller descriptor XML"]
    MENU["Menu XML: types, values, menus, references"]
    FILTER["MX2Filter: relevant parameters and subindices"]
    NATIVE["BX Plus native DLL: parameter model and storage"]
    SET["Native SET file"]
    TRANS["VBus or capability-selected JSON-RPC transfer"]
    DEV["Gateway and physical BX Plus controller"]
    DESC --> UI
    MENU --> UI
    MENU --> FILTER
    UI --> FILTER
    UI <--> NATIVE
    FILTER --> TRANS
    NATIVE <--> SET
    NATIVE <--> TRANS
    TRANS <--> DEV
```

The diagram is a conceptual view of the observed responsibilities, not a claim that every RPT execution path follows a single call sequence.

The descriptor identifies the controller, firmware version, changeset, native library, menu XML, parameter filter and storage format. The menu XML describes values, inherited types, units, limits, defaults, references and menu conditions. The native DLL contains parameter lookup tables, internal data representation and storage conversion. The Java application queries and transfers the appropriate values, using firmware-specific selection and capability-dependent communication paths.

The essential distinction is between **what could exist in a controller family**, **what is present in the installed configuration**, **what can currently be read**, and **what can safely be edited**. These are separate questions.

## 4. What the BX Plus investigation established

### 4.1 Controller identity and complete definition inventory

| Item | Observed result |
| --- | --- |
| Controller | RESOL DeltaSol BX Plus 2.08 |
| Controller address | `0x7112` |
| Changeset | `0x2734DABC` |
| RPT parameter filter | `MX2Filter` |
| Storage version | 3 |
| Menu XML | 15,680 value definitions; 993 menus |
| Native parameter table | 15,683 IDs |
| XML-to-native index coverage | All 15,680 XML indices found in the native table |
| Native hash/index matches | 10,649 XML entries |
| XML-only hashes | 5,031 with no native hash mapping |

Three additional native entries, 54, 57 and 58, correspond to descriptor skip-on-write IDs. Their presence is not permission to expose them as configuration controls.

The distinction between index coverage and hash coverage is important: a definition may exist at a native index without being addressable through the hash lookup. A failed hash lookup is not proof that the value cannot be read by another verified method. Equally, an index in the table is not proof of availability or write access. Discovery must report those distinctions instead of inventing values or silently excluding unknowns.

### 4.2 Types, menu conditions and dynamic configuration

The catalogue contains inherited types, display and storage scaling, enumerations, units, quantization, defaults and conditional references. The Java MX2Filter selects transfer parameters iteratively using storage classification, controlling values and, for applicable categories, explicit editable-action membership. This transfer selection is distinct from menu rendering and authorization.

Examples of selectors include:

| Family | Relevant context |
| --- | --- |
| Solar base and dedicated solar functions | Solar SystemId and native function context |
| Generic optional functions | Function Type and selected instance |
| Extension modules | Module activation and observed module identity |
| Heating circuits and functions | Circuit/function type and installed assignments |
| Heat quantity meters | Meter type and configured inputs |
| Weekly programs | Allocation, initialization and function references |

This selection mechanism explains why a flat list of every XML value is not an adequate configuration UI. It also suggests a more efficient discovery order: read controlling values first, then prioritize their dependent values, while retaining complete safe readable coverage and explicit unresolved results.

Important limitation: the RPT transfer filter is not a complete semantic permission model. In particular, a nonzero SystemId does not by itself establish a specific hydraulic topology, and the precise menu masks, compound dependencies and native assignment semantics are not yet fully reconciled. Do not infer applicability from function ordinals or write permission from menu membership.

### 4.3 Offline SET files

The two actual SET exports each contain 107 blocks of 512 bytes and 7,493 unique parameter records. All records map to native IDs; 7,492 map to XML definitions and one maps to extra native ID 54. Both files have the same key set, with 19 changed values. All 107 block-header CRCs per file were verified.

The 7,492 XML-matched stored records omit an explicit XML storage attribute. The RPT Java model initializes this category to Preferences (storage code 0), rather than unknown. These records cover the entire set of 7,492 XML values with omitted storage attributes in this archive. Preserve both the declared attribute and the effective RPT classification. Absence of that attribute is not sufficient to classify a parameter as nonpersistent or unsupported. Conversely, a parameter appearing in a SET file does not automatically establish that it is safe to write through Home Assistant.

SET files are useful independent evidence for storage layout and round-trip tests. They are not a proposed second live configuration store, and importing a full SET file into a physical controller is outside the agreed integration scope.

### 4.4 Weekly timer: from native bytes to a usable schedule

The catalogue defines 51 weekly program slots (Wsu0 through Wsu50), with seven daily payloads per slot. The native allocator actually supports 50 programs, Wsu1 through Wsu50; Wsu0 has an empty runtime lookup entry (see section 4.12). Each day contains six start/end pairs. An allocated and initialized program differs from an unallocated slot; references from functions link to programs and may not be assumed to confer exclusive ownership.

| Property | Verified representation |
| --- | --- |
| Daily payload | 12 bytes / three 32-bit words |
| Daily values | Six start/end pairs |
| Time unit | 15 minutes |
| Native range | 00:00–23:45 (0–95) |
| Unused pair | FF FF |
| Native descriptor | 0x400C for all 357 timer-day parameters |
| Word order | Successive groups of four bytes, little-endian |
| Allocation and initialization | Separate native parameters; 50 allocatable programs |

For a synthetic example, 08:00–10:00 becomes byte values 32 and 40 (hex 20 and 28). Unused trailing pairs are FF FF. This example is not a site configuration.

```text
Day bytes:  20 28 FF FF | FF FF FF FF | FF FF FF FF
Subindex:       0       |      1      |      2
Word:       0xFFFF2820  | 0xFFFFFFFF  | 0xFFFFFFFF
```

The JNI read/write routines, native SET serialization and native VBus parameter handler address the same underlying byte buffer at subindex × 4. The Java filter calculates the number of subindices from the inherited size. This is direct static evidence of the encoding, independent of plausible-looking decoded values.

**Implementation finding and correction:** the previous Python catalogue parser looked only for a child element named size, whereas this firmware's type declares size="12" as an attribute. The work branch now resolves the inherited declaration, rejects malformed/conflicting declarations and removes the unnecessary MX/SET-derived size fallback. The exact registered archive test confirms all 357 day sizes and the effective Preferences storage category; no new schedule write authorization is granted.

The static mapping is now established for the examined DLL. Full schedule ownership, live coherent reads, validated editing and failure recovery are still required before the schedule can be called delivered. No fictitious midnight sentinel or unrestricted Blob editor is needed.

### 4.5 Parameter writes, storage and bulk transactions

A controller parameter can represent a live value, volatile operating command, persistent setting or internal state. Their transport and storage behaviors are not interchangeable. The established scalar protocol distinguishes volatile write (0x0200) from write with save (0x0400), subject to a verified semantic contract.

The native BX Plus DLL also implements a multiword bulk transaction. The capability response contains the bulk-support bit 0x08. However, the word "transaction" must not be interpreted as a guarantee of database-style atomicity.

| Operation | Static native observation |
| --- | --- |
| Begin (0x1400) | Enter bulk transaction state |
| Stage (0x1500 plus subindex) | Update the underlying parameter buffer directly and mark storage dirty |
| Commit (0x1402) | End the transaction and invoke the storage lock-release/flush path |
| Expiration | Clear the transaction state; restoration of previous values was not observed |
| Rollback (0x1404/0x1405) | No corresponding branch found in the examined dispatcher or Java API |

The Java RPT transfer workflow starts bulk transfer, sends values and commits on completion. It does not establish an atomic rollback guarantee. This firmware finding contradicted the atomic staging and rollback assumption in the unused Python packed-write helper. The development branch now stops on a failed stage, precommit check or commit, reports uncertain outcome, and sends no further mutation or unsupported rollback. Negative fixtures apply a word immediately and simulate refusal/lost response; the full caller-side fresh-read reconciliation and editor remain to be implemented.

**Consequence:** a failure on the second or third word, or a lost commit acknowledgement, can leave an uncertain or partially applied configuration. Recovery must reconcile every word after regaining the session, distinguish previous, intended, partial and unavailable values, and never blindly repeat a mutation or claim successful rollback. The correct behavior of the native flush path and persistence after reconnect/restart must be qualified. Physical power-cycle retention is separate evidence.

### 4.6 Bus ownership, communication failures and relay recovery

The controller offers bus access; acquisition, address matching, request/reply correlation and release are part of the protocol, not optional housekeeping. The RPT Java implementation provides a useful reference for waiting for a fresh free-bus offer and resynchronizing after release on an authenticated connection.

Earlier field observations showed intermittent acquisition failures after manual relay override, including stale last-known modes. A previous fork correction preserves relevant release-parser evidence, but the precise physical cause of recurring offer/response failures remains unresolved. HTTP telemetry availability is not proof of VBus control availability.

The integration must serialize all operations, prioritize foreground controls over discovery, distinguish acquisition/command/release/verification failures, and never present a requested relay mode as authoritative readback. A lost response is not permission to retry a physical command. Relay recovery remains a priority regression under issues [#5](https://github.com/npinguin/hass-Deltasol-KM2/issues/5) and [#8](https://github.com/npinguin/hass-Deltasol-KM2/issues/8).

### 4.7 Detailed menu, storage and type model

Further static examination of the exact supplied XML and Java bytecode establishes the following inventory:

| Item | Count |
| --- | ---: |
| Named root types | 3,197 |
| Type nodes including inline types | 18,877 |
| Menu lines | 13,076 |
| Lines with valueRef | 8,600 (6,031 distinct values) |
| Lines with masks | 7,918 |
| Distinct comma-delimited mask tokens | 1,776 |
| Mask tokens matching a declared value ID | 204 |
| maskVal attributes | 336, all resolving to value IDs |
| extraRef / textRef lines | 1,986 / 1,767 |
| Compound value references | 3,259 |

MenuSystemInfo.LineInfo splits masks into tokens and joins compound masks with a double underscore. It resolves maskVal in global scope and extraRef in local context. Some tokens are presentation controls (e.g. Indented1), some represent access levels and some refer to native predicates (e.g. Solar_Vorhanden and Solar_WfX_IstVorhandeneFunktion). Most are not direct value IDs. Consequently a generic Boolean expression evaluator over current parameter values would not reproduce native menu visibility.

The Java menu model distinguishes an edit action (action code 3) from a value reference. MX2Filter.initEditableValueInfos selects resolved explicit edit actions. No explicit action attributes or elements were found in the supplied BX Plus menu XML; its line children are text. The generic Java edit-action mechanism therefore does not by itself prove that any particular BX Plus menu line is writable. Native callbacks and semantic contracts remain necessary evidence. Do not create write controls from valueRef, masks or labels alone.

The RPT MenuValue storage constants and exact XML counts are:

| Declared storage | Effective category | Java code | Count |
| --- | --- | ---: | ---: |
| Omitted | Preferences | 0 | 7,492 |
| volatile | Volatile | -1 | 3,123 |
| abstract | Abstract | -3 | 2,438 |
| struct | Struct | -2 | 1,915 |
| persistent | Persistent | 1 | 712 |

The Java model also defines Auto (-10). The default field initialization is zero, and parsing an explicit attribute changes that classification. The previous Python catalogue defaulted omitted storage to unspecified. The work branch preserves that legacy declared-storage value and adds the effective RPT category (rpt_storage), avoiding a checkpoint or API compatibility break. The correct normalization retains raw provenance while recognizing Preferences, without translating all preferences to persistent or granting write access.

The generic getAllStorageParameters path includes preferences and the allowParameterization flag. MX2Filter.getRelevantValueIds first excludes handled IDs and negative storage categories, then considers preference, explicit flag or positive storage with confirmed edit action, deferring unresolved selectors and excluding zero selectors. All 21 explicit allowParameterization entries in this XML belong to abstract (14) or volatile (7) categories, illustrating why a generic flag is not sufficient to authorize a transfer or mutation. The two Java selection paths have different purposes.

Compound references occur across preferences (2,744), persistent (308) and volatile (207). Preserve parent-child identity and resolve current context rather than treating the children as unrelated independent registers.

TypeInfo inherits storage and display factors (default 1), applies storage conversion with rounding, and resolves inherited limits/defaults in integer storage space. The finest quantization is the last declared level; 13 types have multiple quantization levels. Proxy types reference flow, temperature/hysteresis, power or pressure selectors. For example, temperature and hysteresis proxies share a selector; a change in presentation unit must not change native identity or reinterpret a raw value with a stale factor. The HA implementation must reject invalid user input rather than indiscriminately rounding it. Validate each selected type, scaling, limits and step against the actual resolved native representation.

**Architectural implication:** definition, applicability, readability, write authorization and storage behavior are independent attributes of one capability. A menu can display an item that is read-only; a stored value can be inactive; a volatile command can be valid without a durable representation.

### 4.8 Solar topology and optional function dependencies

The native model contains an exact topology lookup table, rather than merely a numeric SystemId interval. The Solar_SystemId parameter (index 3416) has native callbacks for interpretation and presentation. Its positive integer value decomposes into three decimal fields. The RESOL manual beginning with firmware 2.07 (pp. 20–34, dotted system notation) independently identifies the first two fields as collector-field count and store count, and the third as hydraulic variant. The native topology allocation and mask-bound callbacks corroborate this interpretation:

```text
A = (SystemId // 10000) % 100  # collector fields
B = (SystemId // 100) % 100    # stores
C = SystemId % 100            # hydraulic variant
SystemId = 10000 * A + 100 * B + C
```

The exact lookup table contains 28 eight-byte records, one of which is ID 1 (fields 0,0,1; remaining topology attributes zero). This is consistent with a no-topology record, not the value zero. The other 27 recognized IDs are:

```text
10101 20101 20102 30101 30102
10201 10202 10203 20201 20202 20203 20204 20205
30201 30202 30203 30204
10301 10302 10303 20301 20302 20304 20305
10401 10402 10403
```

The lookup validates exact combinations and supports partial selection; for example, 20304 is present but 20303 is absent. A native allocation path uses additional record attributes and the selection routine dispatches according to the decoded fields. The two counts are stored in native configuration context offsets 0x1185 and 0x1186 (allocation at RVAs 0x2cec4 and 0x2ced2). The physical meaning of all additional table bytes and exact variant-specific output allocations is not yet proven. Use actual live assignment references rather than generating fixed terminal mappings from these bytes. The menu contains up to five store slots, but the 28-record topology table has a maximum of four stores; a catalogue slot is not a supported or installed topology. Neither the XML numeric interval nor its default 10101 establishes an installed hydraulic topology. In particular, a nonzero selector used in a transfer filter is not a proof of Solar installation.

The XML defines up to three collector groups, five store groups and ten Solar relay slots. It contains 18 dedicated Solar function groups (three tube collector, three bypass, one CS bypass, three frost protection, five external heat exchanger, one target temperature, one readiness and one drainback) and 16 generic Type/Nr groups. Dedicated and generic functions must use the same capability representation, but their dependencies must be resolved from actual function identity, topology and assignments.

For instance, base collector/store sensor-number fields and base relay-number/function fields are volatile, whereas external heat exchanger function sensor and relay assignment fields include Preferences. A name ending in Nr does not establish storage or applicability. Tube collector time window/runtime/pause and external exchanger differential/runtime/target controls need function-specific applicability evidence, not a separate transport or discovery engine. Safety protection and hydraulic reconfiguration remain excluded from operational writes under the agreed scope.

The Java optional-function import postprocessor explicitly orders nonzero Type/Nr configurations as disable type, assign number, restore type. A zero type suppresses that sequence. This establishes that full RPT import can perform disruptive reconfiguration, rather than simply writing independent scalar preferences. Do not reproduce this workflow in routine HA operational edits or silently activate functions.

### 4.9 Commit, inactivity and persistence boundaries

Further inspection of the native begin/stage/commit path shows that the bulk session has an inactivity counter and an associated storage lock. Begin initializes the requested positive timeout and acquires the lock; each stage resets the inactivity counter and mutates the underlying data. Expiry clears transaction state, and no restoration of already mutated words was identified.

On commit, the native handler checks that a transaction exists, clears transaction state, triggers the lock-release path and returns success. When the last storage lock is released, dirty-store flags are scheduled for further processing. The examined return path does not wait for or verify durable physical storage. A successful commit acknowledgement is therefore not a durable-storage receipt. Further dispatcher examination found a 0x1700/1701 echo and 0x1704/1705 range-based checksum over selected native IDs/hashes/values, but no 0x1702/1703 storage-activity branch in this dispatcher. Do not assume the generic VBus storage-activity command is supported by this firmware or use a value checksum as a durable-storage acknowledgement.

The Java virtual model also has deferred storage behavior: Storage updates its buffer and schedules a worker after 2,500 ms; StorageMX uses a 5,000 ms deferred path for custom storage and a separate explicit flush path. These are observations of the Java implementation, not a timing guarantee for a deployed controller. Do not turn these delays or native counter values into a fixed physical persistence timeout.

The implementation must distinguish applied/read-back data, acknowledged completion, uncertain partial application and independently verified retention. Reconnect reconciliation must compare all affected words against previous and intended states. The independent test peer must model immediate mutation, lost responses, expiry, deferred persistence and mixed readback. No automatic replay or rollback assumption may hide an uncertain write.

### 4.10 RPT transport recovery versus the current integration

The Java TransferSerial.getValueById path uses bounded retry of a read, then release and reacquisition on the same authenticated connection, awaiting a fresh offer and verifying the expected controller source. AbstractVBusConnection.releaseBus sends 0x0600 without an explicit release acknowledgement. This is a read-recovery reference, not authorization to retry a physical write.

The current Python open_vbus establishes a fresh TCP connection; its release path sends 0x0600 and waits for the expected master's traffic, with a conditional second release only on silence. Both paths distinguish controller identity and communication state, but their connection lifecycle is different. This difference is a concrete diagnostic hypothesis for the field acquisition/release regression, not its established root cause. Compare actual offer/request/release traces before changing session lifetime or weakening address, correlation or safety checks. Preserve the single bus owner.

### 4.11 Native dynamic constraints and schedule ownership

The complete menu XML contains no explicit constraint elements, even though the native controller provides relational editing bounds. The complete index-to-descriptor join gives a useful explanation: all 15,680 XML indices point to descriptors containing two code pointers within the DLL text section, including abstract and structural entries. In the Preferences category alone (7,492 definitions), 1,757 distinct first callback addresses and 149 distinct second callback addresses are present. Callback presence is not equivalent to read/write authority; the pointer pair and data representation are separate from menu context. It does show why reproducing only XML min/max values is insufficient.

Offline inspection of the original DLL, using the sorted native parameter index table (RVA 0x183500) and descriptor pointer table (RVA 0x18afa0), joined each selected XML parameter to its 16-byte descriptor. The descriptor contains the value pointer, descriptor flags and two code pointers. The following rules are directly supported by the bound callbacks and the shared min/max helpers:

| Family | Coverage inspected | Dynamic bound | Evidence |
| --- | --- | --- | --- |
| Collector selection mask | Tube collector mask callback | (1 << configured collector count) - 1 | RVA 0x23850 reads context +0x1185 |
| Store selection mask | External exchanger mask callback | (1 << configured store count) - 1 | RVA 0x238e5 reads context +0x1186 |
| Tube collector start/end | 3/3 slots, both bounds | End >= start + 30 minutes; reciprocal start maximum | First pair RVAs 0x77687 / 0x77701, remaining pairs 0x7777b / 0x777f5 and 0x7786f / 0x778e9 |
| External exchanger on/off differential, K | 5/5 slots, both bounds | On >= off + 0.5 K | First pair RVAs 0x789dd / 0x78b1f; raw margin 5 with factor 0.1 |
| External exchanger on/off differential, R | 5/5 slots, both bounds | On >= off + 1 °R | First pair RVAs 0x78a59 / 0x78b9b; raw margin 10 with factor 0.1 |

All 13 relational pairs (26 callbacks) were compared offline: each callback references the correct opposite parameter's native index and value pointer, invokes the appropriate min/max tightening helper (RVAs 0x10cdec / 0x10ce24) and applies the expected raw offset. For tube collector time bounds the native offset is 30 in minute representation. These callbacks conditionally tighten the editing bounds based on current context. They establish a valid operational constraint, not proof that an arbitrary raw VBus write always applies the same validation.

This gives an implementation-ready pattern: bind the native family once, derive instances from verified metadata, require live assignment/activation and selected representation, check the dependent values in the same serialized operation, and reject an invalid pair before mutation. Keep the conservative conditional-write gates until the relevant function-presence evidence is established. Do not infer a 7-bit collector or 31-value store mask is valid solely from its XML maximum. The native mask callbacks demonstrate the difference between a schema capacity and the installed configuration. Do not expose topology/assignment mutations under the guise of operating parameters.

Weekly schedule ownership was also examined across the full type inheritance tree. There are 74 value definitions inheriting WochenschaltuhrNr: 16 arrangement functions and 58 heating function/circuit/room-thermostat references. All 74 are Preferences and bind to the same native callback pair (RVAs 0x549ae and 0x54a34); the first callback sets a reference interval of 0–50, consistent with XML. Each of the 51 Wsu slots contains its own Belegt allocation flag, volatile Ttl field, initialization flag and seven daily payloads. The native callback does not establish exclusive ownership or the full lifecycle of allocation/release. A range containing zero does not authorize treating Wsu0 as an ordinary user-editable allocated program. Keep the distinction between a slot, a live reference and its actual active owners. Before editing, re-read allocation, initialization, relevant references and function context; show shared ownership when observed. Do not auto-allocate or reassign a schedule merely to expose a control.

**Implementation implications:** the next V1 changes should correct the metadata parser, introduce family-based dependent constraints using the existing Setting/ConfigurationCapability model, complete the schedule editor on the corrected transport, and qualify failure recovery. Native callbacks can be studied further where a supported operation lacks evidence; it is not necessary to reimplement the controller's autonomous hydraulic algorithm or every display routine. The remaining exact menu predicate/assignment semantics and timer allocation lifecycle must not be described as solved. Retain the entire agreed functional outcome and distinguish intentionally excluded safety/commissioning operations from unfinished operational functions.

### 4.12 Native weekly-program lifecycle

The complete allocation table and its consumers were located in the supplied DLL. This resolves the difference between the 51 catalogue slots and the actual runtime pool of 50 usable programs. Offline comparison of the native table to XML descriptors established:

- Entry zero is empty (all eight bytes zero). Lookup accepts only 1–50, returning entry zero for an out-of-range reference. Wsu0 is catalogue evidence, not an editable runtime program.
- All 50 nonzero entries match both root and week structure IDs and their Monday-data and TTL pointers.
- All 51 catalogue slot layouts have a stride of 88 bytes: seven consecutive 12-byte day payloads (84 bytes), initialization at offset 85 and allocation at offset 87. The native TTL is held in a separate volatile byte array, not in the 88-byte persisted program structure.

| Native routine (RVA) | Observed behavior |
| --- | --- |
| 0x372f4 | Lookup bounded to 1–50; zero and invalid references select empty entry |
| 0x37369 | Count unallocated entries |
| 0x373c1 | Scan for first free slot; clear 88-byte structure, set allocation, initialize a template for specified reference IDs, mark storage and reset TTL; return -1 when none found |
| 0x104ac | Native UI path reads existing reference; when absent, allocates a slot, writes the resulting reference, then enters editing context |
| 0x378f4 | For a valid allocated slot, reset volatile TTL to zero; called by function/circuit paths |
| 0x37937 | Clear an allocated slot and mark storage |
| 0x379a5 | Sweep slots 1–50: clear TTL for unallocated slots; increment TTL while allocated and <=9; otherwise clear the 88-byte structure and mark storage |

The sweep is invoked by the native scheduler (call at RVA 0x35e10); the real-time duration of a sweep is not established. TTL is an aging/retention counter, not an ownership count and not a remaining-seconds measurement. The function callers refresh it by passing the stored program reference. There is no guarantee a slot remains allocated indefinitely merely because it was once observed.

Allocation is also **context-dependent**. The native routine compares 42 specific reference IDs, all verified against the 74 XML weekly references, corresponding to seven heating circuits with their five room-thermostat references. For these, it sets the initialization bit and copies a native 06:00–22:00 daily template into all seven days (remaining windows unused). The other 32 references do not enter that template branch. This is a vendor initialization rule, not an HA recommendation or a live value. The original SET pair independently demonstrates another context where an allocated, initialized program has user-entered daily values.

Implications for V1:

1. Only edit a currently allocated, initialized, positively linked nonzero program. Distinguish unavailable/expired/reallocated from an empty initialized day.
2. Reconcile active referencing functions before the mutation and all affected day words after it. A change belongs to the program itself, not to an arbitrarily chosen referencing function; if multiple owners are observed, clearly show the shared effect. Do not assume exclusivity merely because an initial capture contained one reference.
3. Revalidate allocation/reference context for every operation; if a slot has expired or changed ownership, reject stale intent. Preserve stable slot identity without confusing old content with a new allocation.
4. Creating and assigning a new program is a separate controller configuration operation with native allocation/initialization semantics. Do not invent an allocation by writing flags, copy vendor defaults into live state or manipulate TTL to keep a slot alive. Installed-program mapping remains read-only under the agreed issue #10 boundary; editing existing verified schedules remains in scope.

This is direct static evidence for the native lifecycle, not an executed physical allocation or retention test. The program-to-active-function predicates still require confirmation for each exposed context. The tests should include zero reference, a freed slot, reallocation between observation and edit, shared references, uninitialized/empty schedules, and partial or uncertain updates.

### 4.13 Registered firmware equivalence

The supplied ZIP and pinned ZIP have different container hashes. To remove the remaining evidence gap without changing runtime trust, compare the four member SHA-256 digests through the existing exact-vendor-archive developer test in CI, which already retrieves the registered archive. This is a research/source compatibility check; the pinned archive digest remains authoritative. The first comparison ([source run 46133111124](https://github.com/npinguin/hass-Deltasol-KM2/actions/runs/46133111124)) established byte-identical descriptor XML, menu XML and controller image, but a different DLL digest (registered `a5b6ecc469c65fdd45b49a1c3f1543973677720a8fcf40f1ea363c483982a71c`; supplied `2e850d5a6764488efc4405f88c1249b1bbaae1cfead416c5edc95e91873f7e43`). The full-member equality test correctly failed. Compare PE layout, image base, section flags and section content next; a different whole-file hash does not establish different executable code, nor does identical XML prove binary equivalence. The second comparison ([source run 46133236369](https://github.com/npinguin/hass-Deltasol-KM2/actions/runs/46133236369)) identified different preferred image bases: registered `0x6A880000`, supplied `0x71400000`. The supplied PE has 167,207 HIGHLOW (32-bit) relocation entries and 225 padding entries in 483 blocks. A local simulated rebase to the registered address and reverse rebase restored every original byte. The third comparison ([source run 46133357832](https://github.com/npinguin/hass-Deltasol-KM2/actions/runs/46133357832)) establishes that the images are not merely rebased copies: registered .text virtual size is 1,125,220 bytes versus supplied 1,128,404 bytes, and other section sizes differ. Therefore the relocation normalization hypothesis cannot establish equivalence. The disproven whole-image equality assertion was replaced with an exact registered-fingerprint check and independent, data-only native contract verification. The test `test_registered_native_firmware_contracts` passed in [source run 46133478024](https://github.com/npinguin/hass-Deltasol-KM2/actions/runs/46133478024) at commit `36c07e4`: 15,683 native IDs (15,680 XML IDs plus three native extras), 357 day descriptors (12-byte length and contiguous day pointers), initialization and allocation offsets, and 50 nonzero allocation records with an empty slot zero were verified directly in the registered DLL. Registered index/allocator file offsets are `0x1806a0` / `0x1214c0`; the supplied-image offsets are `0x181300` / `0x122120`. Both XML files and the image are byte-identical. This establishes cross-build structural compatibility for these contracts, not instruction-level equivalence or write authorization. All source regression and exact archive tests, Ruff, Hassfest and HACS checks passed; actual HA lifecycle and publication jobs were skipped. Do not transfer function addresses or instruction-level conclusions across builds without separate evidence. The identical XML provides exact catalogue evidence, while native implementation details remain build-specific until compared. Header and overlay differences are not ignored in the whole-file fingerprints; the registered ZIP hash remains pinned. No additional workflow, vendor binary redistribution or network runtime dependency is introduced.

### 4.14 Instruction-level cross-build verification and first corrections

The two DLLs are different builds, so structural agreement alone is insufficient for transport semantics. We inspected six address-independent instruction blocks in the supplied image and compared SHA-256 fingerprints directly against the registered executable section in the existing CI archive test. [Run 46133822341](https://github.com/npinguin/hass-Deltasol-KM2/actions/runs/46133822341) found four unique exact VBus matches; the two JNI blocks did not match byte-for-byte.

| Native code block | Supplied RVA | Registered RVA | Result |
| --- | --- | --- | --- |
| VBus scalar Blob write copy | 0x470b5 | 0x463f1 | 166 bytes identical |
| VBus Blob read copy | 0x47294 | 0x465d0 | 157 bytes identical |
| VBus bulk command selection | 0x4785d | 0x46b99 | 23 bytes identical |
| VBus bulk Blob mutation | 0x478c9 | 0x46c05 | 189 bytes identical |

The relative position of command selection and the bulk Blob loop is identical. The matched read/write loops use the same 32-bit little-endian word representation and bounds as the supplied build. The bulk loop copies directly to the native parameter pointer. Thus the relevant VBus word mapping and immediate mutation are established across both examined builds, independently of differences in the Java JNI implementation. This does not prove physical retention or authorize an arbitrary live write.

A comparison of the complete dispatcher after masking only PE-declared relocations and external CALL displacements failed in [run 46134041013](https://github.com/npinguin/hass-Deltasol-KM2/actions/runs/46134041013). It is incorrect to claim all commands are equivalent. A narrower comparison passed in [run 46134118291](https://github.com/npinguin/hass-Deltasol-KM2/actions/runs/46134118291), Python 3.13 exact archive step. It independently verifies the normalized bulk begin (242 bytes), commit (172 bytes), stage (495 bytes), actual commit storage-lock release callee (245 bytes) and actual stage dirty-store callee (77 bytes). All control-flow jumps, non-address constants and opcodes remain intact; only the PE-declared absolute addresses and known direct CALL displacements are normalized. The branches also call the same reply routine, and both dirty-store paths call the same store helper. Registered RVAs are 0x469fb, 0x46aed, 0x46b99, 0xd3b6c and 0xfa27 respectively. The 36 exact archive tests passed. The overall run failed only fixture lint (subsequently corrected), not the verified native comparison. This supports the direct-mutation and deferred-storage contract for both builds; it does not establish every other command, physical power-cycle retention or full recovery.

The first runtime corrections are confined to established contracts: inherited size and effective RPT storage in the existing catalogue (legacy storage value preserved), elimination of the inferred-size fallback, and removal of the unsupported rollback assumption in the existing packed writer. Source run [46133991208](https://github.com/npinguin/hass-Deltasol-KM2/actions/runs/46133991208) passed all source checks after the metadata changes. The new partial-write unit regressions passed on both Python versions in [46134079130](https://github.com/npinguin/hass-Deltasol-KM2/actions/runs/46134079130); that run as a whole failed the research comparison and fixture lint, so it is not a green release candidate. Continue the existing full V1 scope; no packed runtime caller or schedule editor is exposed yet.

### 4.15 Translation into native integration contracts

The work branch now binds 52 logical dedicated Solar adjustments, including 42 additional tube collector and external exchanger controls. The exact topology table and selected assignments form a common dependency check; the day-time and differential pairs use the existing numeric and relative constraint paths. The source run [46135132872](https://github.com/npinguin/hass-Deltasol-KM2/actions/runs/46135132872) passed the exact registered archive and existing source gates. Actual installed-function availability and physical operation are separate qualification evidence.

The weekly day codec is shared by discovery and configuration; it decodes exact captured words without treating a historical capture as live state. The existing typed capability model now accepts a text representation of zero to six quarter-hour intervals. The profile binds 350 usable native day definitions (50 slots, seven days), after verifying all 74 reference layouts. The native menu evidence narrows the arrangement timer owners to zone loading, heat exchange and function block (Types 3, 5 and 9), the heating optional timer to DHW heating (Type 2), and the heating circuit/room contexts to their relevant heating or sensor-mode conditions. Allocation and initialization remain mandatory; slot zero, assignment, allocation and TTL are not editable.

Regular refresh re-reads candidate program contexts using the existing selector hints; an action requires fresh resolution of all references, rejects unknown potentially active references and requires unchanged positive and active owner sets and unchanged day words. The existing serialized owner invokes the non-atomic packed primitive once, verifies reconnect readback and classifies uncertain outcomes via read-only reconciliation. No new bus owner, database, scheduler or vendor runtime dependency is introduced. A native HA Text entity is a practical editor for a whole day without inventing an external calendar or modifying individual bytes through an unrestricted service. Reference coverage during normal polling is explicitly identified as known live links; the full check is performed before mutation.

Targeted developer tests cover valid edits, no-op, invalid intervals, shared-owner changes and partial-write reconciliation; the exact archive test binds all 350 day definitions. In [source run 46135635648](https://github.com/npinguin/hass-Deltasol-KM2/actions/runs/46135635648) the Python regressions and exact archive tests succeeded; that run failed formatting only. The independent HA qualification peer now includes immediate packed mutation, committed persistence and native Text action/restart assertions, which remain unexecuted. Do not call this physical qualification or full feature completion.

### 4.16 Bounded RPT-style read resynchronization

The observed field failure after relay changes includes a response/release failure followed by intermittent fresh-connection acquisition failures. The physical cause is not established. Static inspection of RPT 2.02 TransferSerial.getValueById establishes that RPT retries a read, releases the bus and waits for another offer on the same authenticated connection, checking the master source. The existing implementation previously closed the connection after each failed operation. We retain its ordinary fresh-connection lifecycle and introduce one bounded same-connection read-only recovery attempt after a response failure with positively confirmed release. The entire refresh is restarted under a new correlated offer; partial observations and the previous grant are discarded. A failed release, failed acquisition or failed second operation is not retried in that connection. No write action or write verification is eligible, and no idle socket, second owner or scheduler is introduced.

The source regressions exercise actual VBus framing with a controlled socket fixture: read response timeout, positive release, fresh offer, successful read and second release; negative cases cover unconfirmed release and missing new offer. The health snapshot records same-connection read-resync attempts/successes separately from TCP sessions. The independent HA loopback peer also models a missing response with a surviving connection and verifies a single TCP session, positive resync count and zero writes. Actual HA execution remains pending.

Weekly ownership also now rejects indeterminate positive shared references rather than treating unknown conditions as inactive. A known false dependency is required to classify a linked owner as inactive. The regression proves an unchanged owner list with missing activity data cannot authorize mutation, while definite inactive state permits a validated no-op. Exact layout mismatches are rejected. No physical configuration was changed.

### 4.17 Heating configured operating mode versus runtime status

The exact menu XML defines seven persistent `Heizung_HeizkreisX_Betriebsart` values (index 14014 + 495 * (slot - 1)), with native ordinal IDs Automatik, Tag, Nacht, Sommer, Urlaub and Aus. The seven volatile `Betriebsstatus` values are separate runtime state, including Defekt, Frostschutz and other safety/override conditions. Their allowParameterization hint does not authorize treating those statuses as ordinary mode requests.

In every Status_Heizung_HeizkreisX menu, the uncoupled line references its own Betriebsart; the coupled line references circuit 1's Betriebsart. The supplied DLL corroborates this at RVA 0x197ad–0x197fb: it reads the coupling bit and selects either the circuit-1 preference or the local byte. All seven descriptors use flag word 0x10007; the global holiday-days descriptor (19063) is a byte with flag 0x8 and XML range 0–200. The native mode edit callback (RVA 0x7060, per-circuit wrappers 0x709c–0x7190) opens an additional native dialog on Holiday with zero days. Native runtime at RVA 0x196ed–0x19784 handles automatic transition between Holiday and Auto using the stored days and per-circuit OUrlaub flag. RVA 0xd9e00–0xd9e36 decrements the nonzero day counter and marks storage. These are supplied-build instruction-level findings; the registered-build descriptor/enum contracts are separately tested, not a claim of identical runtime instructions.

The integration now uses the existing typed Select and serialized persistent writer for configured operating mode. An active installed independent circuit gets its own control; circuit 1 is explicitly labeled as including coupled circuits. A coupled follower is not an independent write target. The shared typed requested-condition check requires actual positive remaining days before a Holiday request and rejects Auto when automatic holiday would override it. Other valid modes do not depend on an irrelevant missing holiday value. No raw runtime-status write, topology mutation or implicit holiday start is performed. The global duration is now a separate native Number contract: RVA 0x1685 reads the commissioning-completed bit (descriptor 68, native byte 0x71729b7d bit 1), and when set, opens the global day editor (19063). It proposes one day in the native UI when no duration exists. That UI default is not applied by HA: the user explicitly requests 0–200 whole days, and the exact current commissioning flag is checked before save. This is a controller-wide action potentially affecting both automatic heating vacation and Solar holiday behavior. Calendar tracking and other settings remain controller-owned. The source and independent HA tests cover explicit duration setting/cancellation and no implicit start. The independent HA peer covers save/no-op, duration setting/cancellation, coupling transitions, invalid Holiday/Auto, and restart readback; it has not yet been executed. Source regression and exact archive results are recorded in PR #18; physical effects remain separate acceptance.

### 4.18 Heating cut-off thresholds, day period and room setback

The exact menu `Heizung_HeizkreisX_Heizgrenze` references the day threshold in both native heating-limit modes (Tag/TagNacht), and the night threshold and two clock fields only in TagNacht. The assigned outdoor sensor is Sensor2_Nr (menu text Sensor Aussen). Both threshold callbacks in the supplied DLL (first circuit RVAs 0x65d88 and 0x65e8f for Celsius) set independent 0–40 °C bounds and 1-degree increments, without a counterpart constraint in the inspected edit callback. The clock callbacks (0x654a6 and 0x65540) set maximum 1425 minutes, coarse increment 60 and fine increment 15, not a derived weekly program. RPT DayTime quant step=1 is a quantization index (TypeInfo.getTypeValueQuant), not a one-minute increment. Exact selected Fahrenheit metadata is 32–104 °F in steps of 2. The implementation uses the finest established increment and existing scalar write/alias contracts; it does not impose an unproven ordering between the day/night thresholds or clock endpoints.

The room thermostat menu contains setback differential dTAbsenkung, with the native option, sensor type and weekly timer context. The first room's K/R callbacks (0x59b0b and 0x59b98) establish 1–20 K / 2–40 °R in steps of 1/2. Positive option/active/sensor-mode/sensor assignment and timer-option gates are required for the setback setting. Existing room comfort contracts now also check sensor assignment; native weekly owner resolution checks the room Option flag rather than relying on its activity field alone. All seven heating circuits and 35 room thermostats are bound by exact archive validation. No protection, activation, commissioning or assignment changes are performed.

This adds 63 logical settings (112 selected-unit/static contracts), extending the existing heating comfort family from 176 to 288 contracts. Exact source run [46138999781](https://github.com/npinguin/hass-Deltasol-KM2/actions/runs/46138999781) passed both Python regressions (142 tests, 2 archive-only skips), all 36 exact archive tests, Ruff, Hassfest and HACS. The independent HA peer has corresponding actions and restart checks, not yet executed. The existing exact archive test also reports normalized unbound native menu families as a coverage review surface. That inventory is not a list of verified writable values or a new authorization source.

### 4.19 Remaining operating menu coverage

The exact menu coverage report at ff23340 identified 3,163 menu preferences/proxies, 363 bound and 2,800 unbound in 321 normalized families. These are counts of menu references, not of safe writable controls. Remaining families include commissioning and assignment options, relay override settings already owned by relay capability discovery, historical counters, safety/diagnostic settings and additional operating controls.

The supplementary-heating menu exposes signed on/off differentials for non-On/Off modes. Supplied-build callbacks at RVAs 0xadc13/0xadd51 and 0xadc8d/0xaddcb establish reciprocal separation of 5/10 raw units (0.5 K/1 °R). Early-start and blocking callbacks 0x657a8/0x65840 establish the 300-minute maximum. Cooling clock callbacks 0x67acf/0x67b49 establish the 1425-minute maximum and 15-minute increment. The circulation pump callbacks 0x5f9a7/0x5f9e4/0x5fb14 corroborate minimum speed 20%, overrun up to 60 seconds, and idle duration 5–240 raw tenths of hours in steps of five. The existing contracts use positive option and assigned-sensor/output gates; no activation, topology or protective thresholds are changed. Exact archive test passed on run 46140044434 (36 tests); that source run failed formatting only. Both heating pump relay slots now bind their selected start and overrun duration (0–300 s) or temperature (10–90 °C / 50–194 °F); the exact native menu selects time mode 2 or temperature mode 1, and the latter requires the common assigned sensor. The supplied callbacks at RVAs 0x64f74/0x65126 and 0x64e5a/0x6500c corroborate duration and Celsius raw bounds; each relay's active installed pump type and output assignment are checked. The existing scalar/compound writer is reused; no mode or assignment changes. The independent HA peer now covers eleven representative supplemental heating, cooling, circulation and pump actions, invalid requests, dependency loss/recovery and restart; those journeys have not yet been executed. Source run 46140530071 passed 144 regressions (2 expected skips) and 36 exact archive tests; only formatting failed, corrected in 8353e8f. The updated menu coverage is 398 bound of 3163 (2765 unbound in 312 families). These are reference counts, not a write permission metric. Full operational menu reconciliation and actual HA qualification remain open.

### 4.20 Native mixer and timing callbacks — supplied archive rechecked

The owner resupplied RPT.zip, BXPLUS_2.08.zip and a private SET export. The two ZIP SHA-256 digests and all four BX Plus member digests match Appendix A exactly. The SET export contains 107 blocks of 512 bytes; all 107 six-byte header CRCs passed. No private values or vendor binaries are added to GitHub.

Direct offline descriptor-table joins and disassembly of the supplied DLL confirm the same mixer-interval callback (RVA 0x658d8, 1–20), room-factor callback (0x6867b, 1–9) and room-deviation callback (0x686cb, 1–3) for all seven heating circuits. The first mixer on/off callbacks (K: 0xaebb5/0xaecfb; R: 0xaec31/0xaed77) tighten the opposite threshold by 5/10 raw tenths; all seven instances resolve the corresponding separate callback pairs. The exact menu gives a finer 0.1 K / 0.2 °R adjustment step, so an ordinary strict inequality alone is insufficient. The runtime uses the established pair model with explicit minimum separation and positive flow-sensor/mixer-output assignment evidence.

Both heating demand minimum-runtime descriptors share callback 0x64c4b: maximum 120 and step 5, in minutes. The menu places the duration under the minimum-runtime option and provides independent relay and 0–10 V output options/assignments. The existing setting model uses mutually exclusive relay and analogue-only variants, not separate writers. All 16 function-block restart-delay descriptors share callback 0x5eb00: raw 1–1439, coarse 60 and fine 1 in minutes, not the seconds-based Time encoding used elsewhere. The exact archive reports minimum/maximum/quant 1/1439/1 and quant_step 1. Keep its enable flag and output assignment read-only.

The linear heating curve's four selected-unit endpoint callbacks (first circuit Celsius RVAs 0x6666f, 0x66789, 0x668a3, 0x669bd) set independent static limits; room-start (0x66ad7) is 20–60 °C. No reciprocal bound was observed in those edit callbacks. The native interpolation routine (0xdf2b8; 0xdf2fb–0xdf35d) subtracts the two outdoor endpoints and branches on zero at 0xdf330/0xdf334 to the first flow target at 0xdf370; the result is clamped to existing configured flow limits from 0xdf382. Both endpoint orders and equality are consequently valid; no artificial ordering constraint is added. Native configuration translation at 0x19d35–0x19df0 confirms the four endpoint offsets. Heating mode 3 (linear), 4 (room) and 5 (room influence) select these contracts. Room runtime routines 0xdea4d and 0xdeea4 traverse five room thermostats, accumulate valid active measurements, then select raw 1 = minimum, 2 = average or 3 = maximum (0xdec05/0xdec26/0xdec36 and 0xdf149/0xdf16a/0xdf17a). The factor is only relevant in mode 5. Positive room availability requires any complete enabled/active temperature-mode assigned sensor group; multiple rooms still produce one setting. The outdoor assignment is required for linear and room-influence modes. The exact menu inventory now includes verified abstract compound parents even though they carry the non-value exclusion marker; earlier counts omitted these proxies and cannot represent complete operational coverage. The corrected exact-archive developer test reports 4,462 native menu preferences/proxies, of which 1,309 have typed contracts and 3,153 (370 normalized families) remain for semantic classification. This is a review inventory, not a completion percentage or an automatic write allowlist. Remaining families include topology, activation, monitoring, commissioning, protection, historical counters and further operating functions. Full V1 remains open until this inventory is reconciled with the agreed scope and eligible operations are implemented and qualified. New operating contracts use the existing writer; exact registered archive/source tests and independent HA journeys are required. Actual HA and physical evidence remain pending.

### 4.21 Native arrangement mixer, cooling and controller logging

The supplied DLL descriptor joins for arrangement mixer target (first slot Celsius/Fahrenheit callbacks 0x5c78c / 0x5c806) establish raw upper bounds 1300 / 2660, with engineering increments 1 °C / 2 °F. The native menu lists the two assigned mixer outputs and sensor, target and interval together for Type 2. The existing selected-unit parent/child model exposes the target only in an active installed function with positive sensor and both output assignments.

The first heating circuit cooling descriptor callbacks (outdoor cutoff 0x67122, constant flow 0x67319, linear points 0x67433 / 0x6754d / 0x67667 / 0x67781 for Celsius) independently establish the exact static ranges and editing increments. Native menu predicates at 0xc9dd6 and nearby distinguish outdoor/combined cooling trigger modes 0 and 2; the cooling system menu separately distinguishes constant mode 0 and linear mode 1. These are existing configured contexts, not new controls for mode changes. Expose the six ordinary values using the existing exact unit and assignment checks. No reciprocal editor bound was identified in those callbacks; protective min/max flow temperatures and dew point remain read-only. Do not infer native runtime output from a configured endpoint.

The SD interval callback 0x6aee1 establishes raw 1–1200 in one-second increments; raw Time fields do not uniformly mean minutes (compare function-block restart delay in §4.20). SD logging method callback 0x6af8e limits raw options to 0/1, with exact menu labels Linear/Zyklisch. The native menu requires card-present/not-full; additional explicit live card-error, unknown, unformatted and write-protected status checks prevent invalid actions. Display inversion index 18260 is an ordinary Boolean preference, not a change to protection, logging files or physical outputs. No vendor input or private site values are redistributed. Exact source binding and independent HA qualification are required.

### 4.22 Native solar priority and heat-exchange hysteresis

Solar priority descriptor callback 0x235f0 uses the native configured store count at context offset 0x1186 as the maximum. All five catalogue slots share that callback; the verified BX Plus system table permits at most four stores. The priority contract checks the known multi-store SystemId, slot presence and live assigned store/collector/output plus active mode, and rejects priorities above the actual count. No uniqueness constraint was established by this callback. The exact XML static limit of five remains in the binding; the live write guard is stricter. The heat-exchange Type 5 HMinMax selected-unit callbacks 0x5d036/0x5d0c3 establish bounds 0.5–10 K / 1–20 °R and steps 0.5 K / 1 °R. Bind the 16 native parent/alias pairs only with two assigned sensors and assigned output. Solar spread-loading differential callbacks 0x6c51c/0x6c5a9 establish static ranges, but the parallel-loading-possible predicate remains to be resolved before binding that control. No raw or commissioning write is added.

### 4.23 Analogue demand and remaining-menu reconciliation

The owner-supplied BX Plus DLL descriptor table and menu directly confirm both demand slots, Type 1, active mode, enabled analogue output and output reference 1–4. The separate flow feedback option and sensor assignment gate the three feedback controls; the target offset is visible independently of feedback. First-slot native editor callbacks 0x6456f/0x645e9 (target differential, 0–200/400 raw, step 10/20), 0x64663/0x646f0 (feedback hysteresis, 5–200/10–400, step 5/10), 0x6477d (voltage correction, raw 0–10, step 1) and 0x64815 (interval 10–600, step 5) corroborate the exact XML. Voltage correction omits quant in the XML; the explicit name/scale-bound normalization is limited to those two native instances. Device characteristic (temperature/voltage endpoints), continuous voltage, feedback activation, protective flow bounds and hardware assignment are commissioning configuration, not ordinary operating adjustment. No separate writer. Independent HA peer tests and restart evidence extended, not yet executed.

The remaining menu reconciliation now uses the same exact catalogue and the existing diagnostics. An unbound menu preference is categorized as already owned by relay control, runtime/history, assignment/topology, engineering/commissioning, protection, unsupported slot, unverified manual override, hydraulic applicability, program option or unverified operating contract. These are review and write-access reasons, not claims of native immutable access. In particular, program option, hydraulic applicability, manual override and ordinary operating categories remain unresolved until positively reviewed; no activation or safety setting is promoted by a name pattern. Source test accounts for every unbound reference and reports the remaining semantic shortlist. Removed stale per-setting inspection logs from the archive test. The DrainBack XML and native descriptors confirm fill 1–30 min, recovery 1–15 min in half-minute increments, initialization 1–100 s, drain pulse delay 1–30 min and duration 1–60 s. These are not yet writable because installed hydraulic function presence and commissioning/safety implications remain unverified. No assumption from default activation or generic slot number. The remaining independent HA gate is unchanged.

### 4.24 Solar spread loading applicability resolved

The supplied XML and native descriptor table expose the exact native volatile Boolean Solar_ParallelbeladungMoeglich (3439). Its memory location is RVA 0x32a3cf, bit zero, and the native setup computes the flag (write at RVA 0x2d03d); the native menu uses this same value in its spread-loading visibility mask. Thus no inferred parallel-capable topology mapping is needed. Direct callbacks 0x6c51c/0x6c5a9 confirm 200–900/400–1800 raw and step 10/20. The existing selected-unit setting exposes the differential only with positive live eligibility, existing enabled spread-loading option (3424), collector/output assignment and at least two assigned active stores in the exact known topology. The positive pair may be stores other than 1 and 2. No automatic program changes. Archive/source tests and HA peer save/reconnect/restart and refusal when the native bit disappears are extended. HA qualification remains pending.


### 4.25 Ordinary installed-program options

The three reattached owner inputs match Appendix A's two ZIP fingerprints and all four firmware member fingerprints; the original SET export is 54,784 bytes with 107/107 valid block-header CRCs. No private SET values or vendor bytes are committed. Static descriptor and menu inspection confirms 19 native Boolean preferences: Solar pause speed (3420), pump delay (3422), spread loading (3424), and DHW loading pump overrun (11376 + 151 × slot offset, all 16 slots). All 19 use the native generic Boolean callback pair 0x4f2e8/0x4f3aa, with 0/1 limits, explicit BooleanNop menu lines and ordinary preferences storage. These are option flags, not direct pump commands or installed topology changes. Exact archive tests independently bind the corresponding menu definitions.

The Solar switches reuse the existing native assignment/loading conditions, adding exact known topology and validating the companion speed or delay before enabling. Spread loading requires the native eligibility bit, at least two active assigned stores within the actual topology, selected-unit parent/child equality and a valid differential step. The configured companion is never rewritten by toggling an option. An invalid companion blocks enable; a missing/invalid live context blocks mutation. Existing Number entities follow the option, retaining their identity.

DHW overrun requires the existing enabled loading-pump/valve flag, positively assigned loading and demand outputs in their native AktorNr namespace, primary sensor, and secondary sensor for the native Zone variant (mode 1); mode 0 is thermostatic. Switch-controlled activation requires a positive SensorSchalterNr assignment. All sixteen layouts are directly corroborated by XML and native descriptors; the duration is 1–10 minutes (first native duration callbacks 0x5ab4c/0x5ab9c). Reuse the existing serialized write/save/readback, no pump activation or assignment changes. Existing duration authorization is retained. Added focused source regressions for negative prerequisites and no-op, and independent native HA journeys for option/companion state and restart; physical operation is not asserted.

Remaining parallel-relay timing flags are also ordinary Boolean preferences, but the reference output type is RelaisOderAusgangAlleNr, distinct from the controlled AktorNr output; its callback at 0x23552 delegates to 0x517b8 and does not establish a simple numeric range. Do not guess a shared reference namespace or grant new writes until the actual reference-resolution semantics are understood. The remaining options, DrainBack and separate manual override ownership still require semantic review; no blanket scope exclusion.


### 4.26 Seasonal and circulation program options

The owner-supplied BX Plus 2.08 archive matches Appendix A. Join all selected names to their native descriptor indices (supplied DLL) and inherited XML types, storage and menu context. This identified 51 distinct ordinary preferences in eight families, including 44 Boolean flags and seven two-valued selectors. All 44 Boolean descriptors share the native callback pair 0x4f2e8/0x4f3aa; all seven heating-limit mode descriptors share 0x4ff16/0x4ffd8 (raw 0 = Tag, 1 = Tag/Nacht). The native callbacks establish 0/1 bounds; exact registered archive binding checks independently verify the storage, menu and index relationships.

| Native family | Instances | First index / stride | Required program context |
| --- | ---: | --- | --- |
| Arrangement return-flow preheat summer cut-off | 16 | 6694 / 251 | Type 8; assigned output, source, return and summer sensor |
| Heating summer cut-off enable | 7 | 13739 / 495 | Type 1, heating capable, assigned pump, flow and outdoor sensors |
| Heating cut-off Day/Day-Night mode | 7 | 13740 / 495 | Same and summer cut-off enabled |
| Heating energy saving | 7 | 14158 / 495 | Heating capable with installed pump, flow and return sensors |
| Heating automatic holiday participation | 7 | 14176 / 495 | Active installed independent circuit, valid mode, commissioning and day counter |
| Solar external exchanger target-temperature option | 5 | 4091 / 49 | Exact topology/store selection, both sensors and assigned outputs |
| Central exchanger circulation pump run-on/idle | 2 | 10647 / 10650 | Actual assigned pump and native enabled/switch-controlled activity |

The first summer cut-off menu explicitly lists Sensor3_Nr below the enable option; the day/night threshold and clock relationships are described in §4.18. For all relevant temperature/hysteresis companions the parent and selected C/F or K/R alias must agree; enable and mode-change operations validate exact raw steps and bounds, including the quarter-hour day periods when Day/Night is requested. In Day-only mode the night temperature and clock fields are not required for enabling. Energy saving also validates the configured pause/runtime (0–60 minutes each); pump idle duration requires raw 5–240 step 5 (0.5–24 h). External exchanger target temperature and modulation-rise companions use the previously established native bounds. No sensor/output assignment, native protection, preset/default or numeric companion is written by these options. All option writes reuse the same persistent serialized owner; existing numeric entities retain their native identities and conditional availability.

The per-circuit OUrlaub flag is specifically automatic entry from Auto into Holiday when the global day counter is positive: the supplied native runtime at 0x19728–0x19784 tests the flag and counter, whereas 0x196dd–0x19728 reverts Holiday to Auto only when the day count reaches zero. Disabling participation must not claim to cancel an active holiday. The integration edits only the preference, not the runtime operating mode or global counter, and uses the existing coupling boundary.

The exact archive test covers all 51 definitions and applicable dependencies; focused regressions reject invalid steps, missing assignments, wrong heating mode and unassigned switch-controlled activity. The independent HA fixture is extended with representative switches, Day/Day-Night select, no-op, companion visibility and restart assertions. Qualification remains pending until the complete V1 batch is Feature Complete. The remaining parallel reference-output resolution, schedule allocation/option lifecycle, DrainBack and separate manual overrides remain open; no blanket exclusion or scope reduction.


### 4.27 Installed thermal-function predicates

The local owner-supplied ZIP digest is the Appendix A fingerprint (385c12e6…); the exact XML/native sorted-index/descriptor-table join was repeated for all eighty option IDs. Each has preferences storage (no explicit storage attribute), a BooleanNop menu entry, and the native Boolean callback pair 0x4f2e8/0x4f3aa. Independent registered-archive tests confirm layout and type binding for each slot and both unit variants.

| Native option | First index / stride | Count | Installed conditions |
| --- | --- | ---: | --- |
| Arrangement function block thermostat A | 6705 / 251 | 16 | Type 9, assigned output and sensor 1 |
| Arrangement function block thermostat B | 6706 / 251 | 16 | Type 9, assigned output and sensor 2 |
| Arrangement function block differential | 6704 / 251 | 16 | Type 9, assigned output and source/sink sensors 3/4 |
| Arrangement solid-fuel target temperature | 6681 / 251 | 16 | Type 6, assigned pump and boiler/store/target sensors |
| Heating DHW preheat differential | 11398 / 151 | 16 | Type 3, pump, temperature and flow inputs, source/sink sensors |

The BX Plus 2.07 manual p.59 describes function-block conditions as a conjunction, with independently configured on/off thresholds and reference outputs. The earlier manual p.53 also explicitly distinguishes both thermostat orientations and disallows equal thresholds. The exact 2.08 XML defines thermostat limits −40..250°C / −40..482°F, steps 1/2; differential on 1..50 K, off 0.5..49.5 K, target 2..100 K, rise 0.5..20 K (native °R variant has doubled values and steps). The solid-fuel target channel 6682 uses 30..85°C / 86..186°F; the DHW differential uses the same on/off ranges. The selected-unit parent/child must agree, existing values must be representable, and the differential order is off < on < target (where applicable). This preserves the already authorized numeric contracts, without writes to companion settings or changes to output/sensor assignments. Switch-controlled activity requires its configured input.

A function-block predicate is not a direct relay command. Removing the last positively corroborated condition can change output logic materially; all-off runtime behavior has not been proven. Therefore disabling an enabled thermal predicate currently requires another enabled, assigned, valid thermal predicate with selected-unit mirror agreement; unchanged Off is a no-op. This is an explicit unresolved applicability gap for blocks where the remaining predicate is a timer, reference output or flow function, NOT a final exclusion. Resolve those native ownership/validity contracts before Feature Complete, including the genuine all-off behavior. A small shared peer comparison reuses the existing requested-condition checks rather than introducing a second writer or a raw service.

Independent HA fixture coverage is prepared for all five option families, save/disable/re-enable, dependent Number visibility, restart and last-predicate rejection. The actual lifecycle has not been run; complete V1 qualification is still required. Room thermostat activation/option semantics remain a separate open review: the native ActivityMode callback 0x4e2cc/0x4e3a2 establishes 0/1/2 and labels Deactivated/Activated/Switch, but does not alone establish the switch-controlled runtime relationship or whether disabling the Option flag changes ownership/allocation. The weekly timer's Boolean flag is separate from its allocation/reference lifecycle. Neither is granted write access from menu presence alone.

Reference: [BX Plus firmware 2.07 manual p.59](https://www.manualslib.com/manual/2406566/Resol-Deltasol-Bx-Plus.html?page=59) and [earlier manual p.53](https://www.manualslib.com/manual/1625333/Resol-Deltasol-Bx-Plus.html?page=53); exact firmware layout and encoding remain grounded in the supplied DLL/XML.

### 4.28 Existing weekly programs and heating/solar coordination

The supplied BX Plus 2.08 ZIP was verified locally against Appendix A. Joining all native descriptor IDs to the XML and menu references confirms the 74 existing timer flags (16 arrangement, 16 DHW, 7 heating circuits and 35 room thermostats). Each has the Boolean callback pair 0x4f2e8/0x4f3aa; each corresponding program reference has 0x549ae/0x54a34. The menu extraRef links the flag and reference. The 50 program layouts remain the ones established in §4.12. Native TTL refresh 0x378f4 is called from arrangement, heating function and heating circuit/room reference processing; this does not guarantee indefinite retention of an unused program.

Enable only an existing positively identified, allocated, initialized program, with all seven native day values decoded successfully. Read the current reference again around the packed reads. Reject a changed reference, expired allocation or invalid day; persist the flag alone through the existing writer. Disable preserves the day values and reference. Weekly editor availability is reconciled after the change; a valid enabled timer is now a corroborated alternative function-block predicate, closing that part of §4.27. Allocation, assignment, copying, TTL manipulation, reference-output/flow predicates, genuine all-off behavior and room thermostat activation/option semantics remain separate unresolved review items. No physical retention or actual HA lifecycle evidence is claimed.

The same XML/native join confirms 99 further preferences with the same Boolean callback pair. Native first indices and strides are:

| Option | First index / stride | Count |
| --- | --- | ---: |
| Heating start optimization | 13714 / 495 | 7 |
| Heating stop optimization | 13716 / 495 | 7 |
| Cooling daily timer | 14098 / 495 | 7 |
| DHW holiday off | 11281 / 151 | 16 |
| DHW solar off and Tset condition | 11282, 11284 / 151 | 32 |
| Heating supplementary solar off and Tset condition | 14141, 14143 / 495 | 14 |
| Solar backup suppression Tset condition | 4462 / 120 | 16 |

The existing assigned input/output and function mode guards remain authoritative. Enable start/stop optimization only with a valid 0–300 minute companion; cooling uses the existing quarter-hour daily clocks. Solar off uses a positive native store mask within the configured system topology. The Tset condition additionally requires the selected store target/maximum values to match their selected-unit aliases, with target <= maximum and the existing 4–95°C or 40–204°F bounds/steps. Disabling a parent preserves the subordinate preference and hides its control until applicable again. This adds no wiring, sensor assignment, safety override, second writer or raw service. Source tests verify exact layouts and guard behavior; actual HA fixture journeys are prepared but not yet executed.


## 4.29 Installed operating selectors and external input options

Exact BX Plus 2.08 XML and native descriptors corroborate the following additional operating preferences (65 distinct names, 91 typed variants):

| Family | First index / stride | Count |
| --- | --- | ---: |
| DHW thermostat / zone mode | 11378 / 151 | 16 |
| DHW operating-mode switch off option | 11287 / 151 | 16 |
| DHW manual heating input option | 11387 / 151 | 16 |
| Heating circuit weekly day/night or day/off mode | 13704 / 495 | 7 |
| Heating circuit cooling outdoor / external / both mode | 14066 / 495 | 7 |
| Solar collector minimum temperature option | 3533 / 14 | 3 |

Use the existing persistent writer and requested-mode conditions. DHW mode requires assigned demand output, primary sensor, configured pump output when applicable, and ordered selected-unit threshold mirrors; zone mode additionally requires the secondary sensor. The external-input flags require assigned native input references and do not manipulate input state or directly command heat. Heating timer mode requires an allocated initialized week and valid day payloads, plus valid night correction for day/night. Cooling mode checks the appropriate outdoor threshold and/or assigned external input. Collector minimum enable requires a compatible installed system, assigned collector and solar output, and existing valid minimum threshold. Preserve topology, safety limits, input assignments, settings and history.

The earlier reference-output investigation is narrowed by native callback helper 0x258fc: it splits the reference into a low-byte number and high-byte kind; high byte 1 or legacy positive high byte 0 identifies relay, high byte 2 identifies analogue output, other kinds return no reference. Reverse helper 0x2596f constructs kind 1 or 2. This is not yet proof of the complete installed output-number namespace or permission to control a referenced output. Solid-fuel selection callbacks 0x2397a/0x23a21 enumerate active native records and use a record-specific ordinal for the selection bit; a simple assumption that every mask bit is an arrangement slot is not justified. Both remain open along with room thermostat activation, type-specific activity and protection semantics, weekly allocation, and remaining operational modes.

The exact firmware and developer source tests corroborate the 65 bindings; actual HA lifecycle and physical behavior are not yet qualified. The larger numerical target is not an acceptance criterion that permits speculative writes.

## 4.30 Installed room thermostat activation and thermal operating modes

The 2.08 exact catalogue and native callbacks distinguish a configured room thermostat Option, its activity byte, and its sensor type. The activity callback pair (0x4e2cc/0x4e3a2) uses the generic ActivityMode enumeration 0/1/2. The room structure has separate temperature/switch sensor references (first room indices 13834/13838), but no distinct activity-switch input. The documented temporary activation journey has two states and retains settings (RESOL DeltaSol BX Plus manual, room thermostat section). The installed heating/combined circuit contract exposes Deactivated/Activated only; observed mode 2 is not normalized to either state and remains unresolved. The Option flag and sensor/output allocation are unchanged. The cooling-only case still requires specific runtime evidence. Room-controlled flow modes must retain at least one active valid sensor room. An active room timer requires an allocated, initialized week with valid packed days; a changed activity invalidates affected shared weekly editors before refresh.

Added contracts (85 distinct parameters, 117 selected-unit variants):

- 35 room activation selectors and seven HC-off preferences.
- Seven supplementary-heating modes (thermostat/zone/on-off; native callbacks 0x656b7/0x6578d). Temperature-based modes require the assigned sensors and ordered differential thresholds; on/off does not require an unused temperature threshold.
- Four shared pump start/run-on mode selectors (none/temperature/time; native callbacks 0x503b5/0x5048b). Validate only requested-mode dependencies.
- 32 DHW preheating target and hysteresis settings (16 installed slots each, TMax 20–90 °C or 68–194 °F; dTMax 0.5–10 K or 1–20 R). The manual's DHW preheat section describes these as pump speed regulation, not a potable-water safety limit. Require flow/temperature/pump assignment and validate configured optional valve/differential references.

Reference-output research: 0x258fc decodes the reference kind and number; 0x231f9 and its table distinguish local relay and extension-module ranges, and 0x23474 resolves analog outputs. The separate actor registry (0x10f72/0xb8113) resolves an AktorNr to a dynamic record; 0x12101 uses record relay/analog fields for labels. It is therefore not correct to compare a raw AktorNr to a reference relay number to detect self-reference or dependencies. The function-block reference-mode catalogue has OR/AND/NOR/NAND; actual reference status and ordering/ownership still need proof before enabling the reference-dependent writes. No broad actor ID alias or raw write fallback has been added.

Exact archive and targeted source regression tests corroborate the bindings. Independent HA peer cases have been extended; actual HA lifecycle and physical acceptance remain NOT_RUN. General activation, RTH mode 2/Option, cooling-only room applicability, reference-output/flow predicates, weekly allocation and remaining hydraulic/override semantics stay in the full 1.2.17 scope.

## 4.31 Callback-first reverse engineering of remaining native families

On 2026-11-28, rejoined the complete pending semantic review from successful exact-head source run [46151243087](https://github.com/npinguin/hass-Deltasol-KM2/actions/runs/46151243087), commit f1b4e605, to the owner-supplied 2.08 ZIP (SHA256 385c12e6646c3aeb2efe45c24dd6b7b6f46fb179724408f24090bc44765f5b9e). Used the existing XML menu preference/proxy inventory, the same normalization rule (digits following a nondigit become X), and the native sorted-index and descriptor tables in §4.11. Excluded compound children; matched the exact pending list count, 388 names in 64 families. No vendor bytes or private SET values are committed.

| Supplied-build native callback pair (RVA) | Parameters | Review implication |
| --- | ---: | --- |
| 0x4f2e8 / 0x4f3aa | 235 | Generic Boolean editor, 24 families; classify semantic context separately |
| 0x4e2cc / 0x4e3a2 | 85 | Generic ActivityMode editor, 14 families; installation and transition semantics |
| 0x5e9fb / 0x5eae5 | 16 | Function-block reference logic |
| 0x55c17 / 0x55c7a | 10 | Solar standby/holiday priority |
| 0x53f9b / 0x5402a | 7 | Solar standby/holiday temperature parents |
| 0x66e63 / 0x66f39 | 7 | Heating remote-access mode |
| 0x50817 / 0x508a6 | 4 | Solar standby/holiday cooling differential parents |
| 0x252ba, 0x25333, 0x25367, 0x2539b / 0x4f78c | 10 | Four manual override owner classes |
| Six activity wrappers / 0x4e3a2 | 6 | Demand/pump/valve instance-specific editor and change callbacks |
| Eight other single-instance pairs | 8 | Loading, holiday mode and DrainBack |
| **Total** | **388** | **25 distinct pairs; 61/64 families (382 parameters) share a single exact pair within each family** |

The two generic pairs cover 320/388 (82.5%). This is editor-code compression, not proof of equivalent runtime behavior, access rights or completed scope. The six activity exceptions are important: demand wrappers 0xa0adf/0xa0e65 call 0x63e29, pump wrappers 0xa11eb/0xa12b3 call 0x64e1d, valve wrappers 0xa137b/0xa13af call 0x6527e. Each helper calls generic ActivityMode editor 0x4e2cc then passes 1 to upper-bound helper 0x10cdbe (writes context +0x20 and +0x10). Thus these six editor contexts restrict the upper bound to 1, despite their shared ActivityMode type. Each wrapper also installs a different change callback in editor context +0x5c (0x7259, 0x7287, 0x76e3, 0x7711, 0x780a, 0x7838). These compare old/new and call the respective demand/pump/valve-specific routines with the instance number and new value. Do not assume raw VBus writes invoke these UI change callbacks or reproduce their effects. Investigate runtime/write path before permission; common encoding alone does not authorize mode 2 or hardware allocation.

Native index stride and storage pointer stride are independent, but both are repetitive. Spot-checked first two instance activity descriptors: arrangement index +251 / pointer +204 bytes; solar optional +120 / +60 bytes; heating optional +151 / +88 bytes; heating circuit +495 / +314 bytes; HQM +133 / +28 bytes. Room thermostat Option uses index +32 within a circuit and +495 between corresponding rooms in successive circuits, first two pointers +20 bytes. Same callback can also use different descriptor flag words (room Option 0xffff versus parallel relay ONachlauf 0xfffd). Never derive bit layout or physical actor identity from index stride alone.

Next investigation should operate on the existing evidence at three levels: (1) shared editor/encoding/limits by callback pair and type; (2) instance layout by exact indices, pointer/flags, menu membership and actual owning Type; (3) semantic runtime paths: read/write cross-references to the target storage byte/bit, transition callbacks and referenced actor/sensor/program registries. Normalize relocated code references for comparison across supplied and registered builds, but preserve callback wrappers, bound instance constants, descriptor flags and dependency identities. For each proven mechanism expand all exact instances using existing Setting, Dependency, AnyDependencies, PeerComparison, WeeklyProgram and requested-condition helpers; exact archive binding and developer tests for all instances, representative positive/negative transitions in independent HA peer. Do not add a second runtime catalogue, generic raw writer or new governance. An offline audit can be incorporated into the existing exact archive test if needed, rather than a separate production parser.

Prioritize common dependency bottlenecks: ActivityMode runtime transitions (91 including six special wrappers, one belongs to DrainBack); reference actor resolution (32 parallel relay timing flags + 32 function-block reference enable/mode flags); allocated room/option lifecycle (35 room flags); solid fuel and hydraulic/assignment-dependent option groups; then standby/holiday and isolated overrides. These are research surfaces, not commitments to grant write permission to every member. Existing numeric contracts and all 388 pending reviews remain unchanged by this analysis. Actual HA qualification remains pending until complete agreed V1 scope.

## 4.32 Shared activity runtime evaluator and first installed-context expansion

The supplied DLL routine RVA 0x10e8c (150 bytes, through return at 0x10f21) establishes the common activity evaluation independently of the editor callback. It receives a two-byte configuration pointer and a separate presence argument. Absent returns status 6; present mode 0 returns 9, mode 1 returns 10, and mode 2 requires a nonzero signed switch reference, resolves it through 0x25ba1, and returns 10 only if the resolved runtime sensor state's bit 0 is set, otherwise 9. Unknown modes also return 9. In the supplied disassembly 34 direct CALL sites use this routine. Several callers compare the result to 10 and write the resulting Boolean into the function's working state (e.g. 0x131f2, 0x1979b, 0x36321); the pulse accumulation path at 0x36cb5 also branches on it. Thus this is not merely a label formatter. This evidence does not establish every caller's full transition consequences.

The registered-build exact archive test independently finds the entire evaluator at RVA 0x10214. Normalization zeros only the four-byte relative CALL displacement at body offset 0x5c (opcode offset 0x5b); SHA256 7abb4b99cbd75f3c497e17444b38044bfffa1bbd43399e0207b464c54ee43795. All 55 new activity parameter descriptors in that build share the same callback pair, flags 7, and a mode-byte pointer exactly one byte after the corresponding activity-switch assignment. This verifies the shared mechanism across the two distinct images without transferring their absolute callback addresses. Source run 46152147173 passed 164 developer tests (2 expected skips), 36 exact archive tests including this fingerprint, Hassfest and HACS; formatting was the remaining source-gate failure on that revision.

The common typed Select uses the existing writer, exact Type context and requested-condition model. The 55 distinct names/142 context variants are:
- Arrangement 16 names, installed Type 2 mixer, 3 boiler loading and 5 heat exchange (48 variants).
- Heating optional 16 names, Type 2 DHW, 3 preheat, 4 thermal circulation variant 0 (48 variants).
- Solar optional 16 names, Type 6 backup suppression and 7 parallel loading relay (32 variants).
- HQM seven names, Type 1 measured-flow without reference relay, Type 2 impulse counter (14 variants). Activity remains controller-owned even if the telemetry meter disappears, while existing HQM display entities retain their device ownership.

Activation validates assigned inputs/outputs, applicable selected-unit temperature companions and ordering, and an initialized valid weekly program if enabled. External-switch mode additionally needs the existing assigned switch. Deactivation writes only the native mode; it does not write Type, output assignments, references, history, or companion preferences. No-op and dependency refresh use the existing coordinator. Actual HA mode transition cases are prepared, not executed. Physical retention, sensor state and actuation remain separate evidence.

Coverage caveat: the name-based exact inventory now reports 1,927 bound of 4,462 and 333 remaining pending unbound names (291 program, 24 operating, 8 DrainBack, 10 manual). The 55 newly bound names are **not fully closed across all Type contexts**. Other arrangement types (including reference-dependent functions, solid fuel, error and flow protection), other heating contexts (including disinfection and circulation variants 1–4 with timer/assignment lifecycle), other solar generic types, estimated-flow/reference-relay HQM, dedicated solar, store/circuit/supplementary modes and the six special editor transition wrappers still require separate semantic review. The existing weekly-owner model currently covers heating optional Type 2 only; the circulation menu exposes a separate timer path through its variant selection, so investigate its actual use of the same native reference before granting circulation schedule-related activity. Do not infer those contexts from the shared evaluator or drop them from V1 acceptance.

## 4.33 Circulation weekly ownership: native variant predicate

The supplied 2.08 menu defines circulation variants 0 thermal, 1 timer, 2 thermal plus timer, 3 demand, 4 demand plus timer. The Type 4 menu links the same `Heizung_WfX_SchaltuhrNr` preference as Type 2 DHW; in slot 1 the reference is index 11346 and variant is index 11405 (both stride 151). The generic `OSchaltuhr` at 11288 is a separate native preference. The supplied DLL runtime at RVA 0x1f013 reads variant at record offset 0x51, establishes the timer flag for exactly 1, 2 and 4 at 0x1f06b–0x1f092 and calls the weekly evaluator 0x37aec at 0x1f1d1 with the reference at record offset 0x4b. Its activity call at 0x1f1a1 uses the shared evaluator; TTL refresh at 0x1f006 also reads that reference. The native weekly lookup at 0x37a5c checks allocation. This corroborates the menu and reference layout, not physical operation.

The existing weekly owner now has an alternative context for each of the sixteen heating functions, rather than creating duplicate owners or new controls. Type 2 retains its original activity and timer-flag predicate; Type 4 uses activity and the timed variant. A known false condition must disprove both alternatives before classifying the owner as inactive; missing variant data cannot authorize a shared edit. Full live read checks both contexts and preserves all 74 reference identities. The existing timer-flag generator remains Type 2 only. Targeted source regression exercises all five variants, unknown variant, stale active ownership, no-op and unchanged identity in the existing shared-day test. This is an ownership correction, not authorization for changing the circulation variant, allocating a program or enabling new activity contexts. Those contracts and full HA qualification remain open.

## 4.34 Circulation activity: all installed variants

Rechecked the supplied 2.08 XML for all circulation menu dependencies and the supplied DLL runtime at RVA 0x1f013. The runtime reads the variant byte at +0x51, selects the input reference at 0x1f092–0x1f0ba, copies selected-unit thermal thresholds at 0x1f0f4–0x1f142, and copies demand delay/runtime/pause at 0x1f146–0x1f186 (pause is converted from minutes to seconds). The exact menu includes the demand input at 11311, thermal input at 11290, output at 11321, runtime 11406 (60–900 seconds, 15-second step), pause 11407 (10–60 minutes) and delay 11414 (0–3 seconds), all with stride 151. Timed variants use the already verified reference at 11346, not the DHW timer flag. The previous single thermal-only activity contract now validates the applicable group for each of the five variants. No new parameter identities or writer; existing activity modes 0/1/2 remain unchanged.

Developer regression covers all sixteen slots and five variants, missing required dependencies, invalid timer data, invalid runtime increment and external-switch assignment. Exact archive checks retain 55 distinct activity names and 142 contracts while checking the five variant ordinals and schedule reference. Independent HA peer now permits packed reads of all configured week-day fixtures rather than incorrectly restricting reads to two indices; its Type 4 activity fixture exercises the native actions and rejected expiry/demand cases across all variants. Full HA qualification remains pending. Changing the variant itself, commissioning assignments and allocating programs are separate native lifecycle concerns, not granted by activity proof.

## 4.35 Batch review of restart delay and dedicated solar activity

The exact-head source run 46153563114 confirms 1,927 bound names and 333 pending names after circulation context expansion, with all source jobs PASS. Group the remaining native families by runtime semantics rather than parameter-name order.

The supplied Type 9 arrangement function-block native descriptor at 6743 uses flag word 0xfffc (all 16 slots, stride 251); duration descriptor at 6744 points 42 bytes earlier. Runtime 0x15563 tests bit 3 at the record's +0xca; when the option is off it clears the restart-delay state and permits the normal predicate result, while 0x155f5–0x15608 reads the duration at +0xa0 and multiplies minutes by 60 on the transition. This is distinct from the other function-block predicates. The existing duration contract and native owner are reused; the new Boolean preference checks installed Type 9, active/switch-assigned function and output, and a valid 1–1439 minute duration on enable. It does not alter the actual predicate set or issue a relay command.

All eight dedicated solar activity descriptors use the same native pair 0x4e2cc/0x4e3a2, flag 7, mode pointer +1 relative to their switch assignment. Native pointer tables 0x13f9a8 (tube collector), 0x13f9d8 (bypass), 0x13fa2c (CS bypass), 0x13fad8 (target temperature) connect to the existing activity evaluator. CS bypass runtime 0x2fe9c–0x2ff69 and target-temperature runtime 0x31ed5–0x31f72 directly call it (0x2ff12 and 0x31f44). The exact XML defines 3 tube collector slots (stride 18), 3 bypass slots (31), one CS bypass and one target temperature. Their existing validated numeric controls and assignment model supply the activation companions. Use the same Select and writer, live topology/collector-mask validation, installed sensor/relay evidence, native threshold/timing constraints and external-switch input when requested. No write to masks, setup, protection flags or assignments.

This batch adds 24 distinct candidate bindings (16 restart-delay flags, eight activity modes). Exact registered archive tests independently check indices, all activity descriptor pairs and restart flag/duration pointer layout; developer tests cover every instance and missing/invalid dependencies. Independent HA peer exercises save/readback, no-op and dependent availability; actual HA qualification remains pending. The remaining 333-name baseline is not declared reduced until exact archive CI measures it. No changes to the other unresolved actor-reference, flow, allocation, safety or manual-override semantics.

## 4.36 Native actor registry and reference-dependent controls

The supplied 2.08 DLL at RVA 0xb8113 dispatches IDs 1–100 through a jump table at RVA 0x293e0c. Joined every entry to the existing native index/descriptor table: all 100 returned records match AktorN_Funktion, AktorN_RelaisNr and AktorN_AusgangNr, respectively at record offsets 0/2/3 and catalogue indices 2660/2661/2662 + 5*(N-1). Entry zero and out-of-range IDs return null. The physical output records are separate: relay role pointers form a contiguous 45-record array at 4-byte stride, with local 1–14, modules 15–39 (five groups of five), virtual 40–45, then analogue 1–4. The reference-label jump table at RVA 0x122d08 confirms local/module ranges; catalogue descriptors independently identify all role fields. AktorFunktion is a 16-bit role+instance, not the actor ID; the native label routine 0x23bce uses the low byte as role and high byte as instance. Free/temporary roles are not proof of assignment.

The complete 115-byte reference decoder at 0x258fc–0x2596e has SHA256 8eff49107718eba0bd1cbef241e3220dd4e081f46e8ba52262acac0e6f5657ad. High byte 0/1 represents relay, 2 analogue, invalid kinds return no output. Legacy and explicit relay encodings are equivalent; compare canonical physical references, not raw actor IDs. The Type 1 parallel relay runtime 0x1313f decodes the stored reference at +0x12, reads flags at +0xc9 bits 2/3 and durations at +0xbf/+0xc0 (minutes to seconds). Type 9 function block routine 0x14f2b reads the reference enable bit at +0xca bit 2 and the mode at +0xc4; the five consecutive 16-bit references at +0x96 through +0x9e are decoded at 0x150e7/0x15110/0x15139/0x15162/0x1518b. Native ordinal 0/1/2/3 maps internally to 1/0/3/2; XML labels are OR/AND/NOR/NAND. Do not expose the internal reordered mode.

The existing typed parameter owner now reads only the referenced actor records, then the exact physical role/module evidence, and re-reads links/registry before authorizing a write. Actor record and native function role must agree; the actual mapped outputs must have that role. Reference slots are read-only, zero is unassigned, all nonzero references must resolve positively, reject duplicate canonical references and self-reference to either own output. Missing module-presence lookup may use only the existing exact-profile registered module exception; explicit contrary data remain disqualifying. Capability reference context is compared on every action/reconnect, including a different still-valid physical reference. No extra poller, all-actor scan or writes to assignments. Added 64 candidate contracts across 16 slots: parallel delay/overrun enable (32), function-block reference enable and mode (32). Existing parallel timing controls reuse the same reference check. This covers positively verified existing assignments, not commissioning or proof of indirect hydraulic feedback safety. Other actor consumers still need semantic review. Exact registered archive, all-instance tests and independent HA peer scenarios are added; actual full HA lifecycle and physical acceptance remain pending.

## 4.38 Registration lifecycle and additional arrangement activity contexts

The supplied 2.08 DLL scalar VBus write path (0x4700f; scalar branch 0x47185–0x471d0) calls 0x10acb3, which checks descriptor word +6 bit 0 before invoking a value-change callback at 0x10ada0. The generic mutation is performed at 0x10aa96 and the common post-write routine 0xa665 is called at 0x10adb7. The latter handles compound values, special indices, storage-dirty marking, change recording and UI bookkeeping. No direct call to the full registration pipeline was identified on this scalar path.

All 99 remaining registration-dependent Boolean fields in the five largest families have the generic editor pair 0x4f2e8/0x4f3aa and zero high descriptor word: solid-fuel mixer (16, 0xfffa), flow predicate (16, 0xfffb), DHW load pump (16, 0xfffd), preheat valve (16, 0xfff9), room option (35, 0xffff). The registered-archive test independently joins every field to its descriptor and checks both the flags and common editor pair. A menu editor callback is not a scalar-write registration callback.

Explicit native reconfiguration at 0x2bfc calls full setup 0x35edb followed by 0x35a98; staged setup 0x35b04 calls arrangement, heating and circuit registration. The periodic path 0x2c2b calls 0x35a98, not the full setup routine. GUI assignment paths include an explicit full reconfiguration after changing the buffer. The setup helper 0x10bfc can clear a nonzero sensor reference at 0x10ccc when the input is disabled or invalid and mark storage dirty at 0x10ce5. Type 9 flow registration at 0x14e1c–0x14e59 uses this helper with the enable flag. DHW load pump and preheat valve setup also consume their option bits (0x1dabc and 0x1eb0e). A forced reconfiguration or reset is therefore not a preservation-safe generic solution. These 99 flags remain unresolved; scalar preference readback cannot establish that a newly required input/actor was registered. No raw write, reset, assignment replay or fabricated physical proof has been added.

The existing three-mode activity preference is independent of these allocation options. Native configuration translation for Type 1 parallel relay (0x131f2), Type 8 return preheating (0x14b5a), and Type 11 return mixing (0x15ed1) calls the shared evaluator 0x10e8c. Type 1 reads the encoded reference at 0x1313f and converts enabled delay/overrun durations in minutes to seconds. Type 8 selects summer cutoff at 0x14b05; Type 11 selects internal circuit mask at 0x15dd9–0x15eb0. The existing activity contract now covers these 48 additional Type/slot combinations. It uses the prior actor resolver, unit-aware thermal values, optional summer input, and existing internal-circuit or external-adjustment context. Mode 2 requires the assigned activity switch. Deactivation retains existing assignments and values. No additional unique names are counted for these 48 variants. Field and HA lifecycle qualification remain open.

For the two heating-demand slots, the native configuration translation reads the minimum-runtime enable bit (record +0x39 bit 6, 0x1c673) separately from the stored duration (+0x36, 0x1c68a), converting minutes to milliseconds at 0x1c691. Both descriptors use 0xfff9 with the ordinary Boolean editor pair. The switch reuses the existing relay/analogue assignment gates and validates 0–120 minutes in five-minute steps when enabling, without editing the duration or assignment. The hidden heat-exchanger circulation activity menu line has mask Never; its runtime at 0x12911 tests nonzero rather than the shared three-state evaluator. That activity remains open, not assumed equivalent.

### 4.39. Solar operating programs and supplementary heating

The native solar registry uses Type/Nr at 4409/4410 plus 120 per slot; readiness and drainback are dedicated instance 1 (types 8 and 10). The periodic translation uses readiness at 0x310da, drainback at 0x30d29, store activity at 0x2ed99, and holiday cooling at 0x2ee8d. Drainback's fill/delay minutes are multiplied by 60, recovery tenths of minutes by 6; initialization and pulse duration are seconds. Booster is a separate actor-allocation option at 0x30c0a/0x30c22, not an ordinary operational switch. Collector cooling is bounded by the collector emergency threshold minus 100 Celsius raw units or 180 Fahrenheit raw units (0x24855/0x248b7); emergency settings are not written. Cooling priority uses zero or a native store number, capped by the installed topology. The exact 2.08 topology table contains at most four stores, so the four remaining fifth-store activity/cooling entries are explicitly unsupported, not implemented writes. Holiday cooling mode and installed readiness activity transitions validate the selected-unit emergency margin, configured store priorities and enabled store-cooling companions. The readiness variant itself remains read-only in this batch. Heating circuit DHW priority bit is translated at 0x19c56; supplementary activity shares the evaluator at 0x19b25. All contracts use existing writer and installation evidence; no reinitialization or actor reallocation.

## 5. Architecture: a single native Home Assistant integration

### 5.1 Purpose and target model — 1.2.20

Build on the existing integration, its controller-native device/object model, catalogue, coordinators and HA entities. The objective is one consistent operational and configuration experience with less communication, a measured five-second operational observation cadence and responsive verified controls. The controller remains the authority for actual state, installed topology, configuration and physical safety. The original HTTP integration must remain recognizable and independently useful without VBus credentials.

Normalize at the source-adapter boundary, reconcile once by semantic identity, and project the same logical property to all consumers. Do not postpone canonicalization to the dashboard or create another store alongside the native observations.

```mermaid
flowchart TD
    BX["RESOL gateway / controller / modules"]
    HTTP["Existing HTTP adapter: bulk telemetry"]
    VBUS["Existing VBus adapter: targeted reads and writes"]
    CAT["Verified RPT / native protocol definitions"]
    N["Normalize source identity, mapping, value and timestamps"]
    CAP["Canonical Device → Object → Attribute<br/>Source bindings / observations / selected value"]
    PLAN["Existing discovery and priority refresh planning"]
    HA["Native HA entities / devices / automations / optional dashboard"]
    BX --> HTTP
    BX <--> VBUS
    HTTP --> N
    VBUS --> N
    CAT --> N
    N --> CAP
    CAP --> HA
    CAP --> PLAN
    PLAN -->|"due bulk observation"| HTTP
    PLAN -->|"needed native reads"| VBUS
    HA -->|"authorized user intent"| VBUS
```

These are logical responsibilities inside the existing implementation, not new services, threads, registries, caches or a second control engine. The HTTP and VBus coordinators are protocol owners, not relay- or other control-type owners. The VBus owner serves every verified native parameter capability with the same serialized admission and confirmed readback path. The canonical logical attribute selects the newest valid comparable capture; use source preference only where the verified contract resolves ties or incomparable source clocks; unresolved conflicting observations remain unresolved. Never assume gateway packet time and local VBus receipt time share a clock, or substitute a delivery timestamp for a physical capture time. Independent transport observations cannot authorize writes without the existing current identity, layout and parameter contract. Keep HTTP independent of VBus at the transport boundary. Reuse the current native coordinators and single serialized VBus grant/write owner; the canonical contract is shared across discovery, refresh, control, diagnostics and HA projection.

### 5.2 Identity, source bindings and observations

**Current corrective evidence (post 1.2.20 TEST, #19):** the official RESOL `resol-vbus` binary specification `src/vbus_specification.vsf`, datecode 20240922, Git blob `4b3058e23df88ed35267f64dd9beaddc4bb62691` ([source](https://github.com/danielwippermann/resol-vbus/blob/master/src/vbus_specification.vsf)), defines distinct device names for 6651 (EM #1), 6654 (EM #4), 7113 (BX Plus [Modules]) and 7E61 (BX Plus [Module #1]). The 7113 broadcast contains module 1/2 temperature fields; the 7E6n broadcast contains the corresponding module-local temperatures and five actual pump-speed fields. The 665n → controller 0100 packet supplies six resistance values. The controller → 665n 0200 template has ten speed channels paired with timers and sensor-output-type fields, with a masked destination address. Different destinations are distinct command targets; do not merge them as duplicate actual outputs. HQM 713n broadcast includes total/today/week energy, power and total volume. This confirms packet semantics, not installation/active parameter readability or safe registry retirement. The profile mapping uses this evidence; unknown/unsupported fields remain visible and explicitly unmapped. Parent temperature reads in Wessels diagnostics are raw-only, child reads unresolved, so do not substitute a guessed unit encoding.

| Layer | Canonical meaning and evidence |
| --- | --- |
| Device | Verified gateway serial, bus channel and native controller/module address; reuse `DeviceIdentity` and observed inventory. |
| Object | Native physical input/output, installed function slot, HQM, module or shared weekly program; use verified native references, existing relay group/number and function/weekly identities. Transport grant grouping is not necessarily object identity. |
| Attribute | One semantic property of that object, with normalized type, unit, meaning and access contract; distinguish measured value, requested setpoint, configured mode and actual output. |
| Source binding | HTTP native packet/field path or VBus parameter name/index/changeset, with verified conversion and mapping provenance. Multiple routes may represent the same attribute. |
| Observation | Validated value, source, exact source mapping, absolute `observed_at`, and `captured_at` only when the original measurement time is known; explicit availability/quality and retained last-known evidence. |

Reuse actual HTTP header/field IDs, names, units, addresses and values; reuse VBus response correlation and RPT type, encoding, limits, options, storage and native reference metadata. Add only the semantic identity, provenance and observation metadata required by the shared model. Display labels and transport-specific addresses/indices are not canonical attribute identifiers. Do not infer equivalence from equal values, similar labels, a shared device or a sensor reference number. Resolve exact device, object, property meaning, encoding/unit and applicability first. Unresolved or conflicting mappings remain separate and observable; they do not authorize deduplication, topology assumptions or writes.

The selection policy follows the actual [Audi Connect fork](https://github.com/npinguin/audi_connect_ha/tree/3b5dc742882d742908d03a493ed43785d6b9b8c2/custom_components/audiconnect/v3): canonical attributes with reviewed source bindings, live route discovery and per-source observations; newest valid comparable capture wins, with source preference as a tie-breaker, not a replacement for evidence. Audi does not establish semantic equivalence by coincident values. RESOL should reuse that principle, not copy its cloud registry or transport framework.

A successful HTTP bulk response establishes receipt time, not necessarily controller capture time. Missing capture remains unknown; a later receipt alone must not override a known newer capture. If no comparable capture exists, retain explicit uncertainty and use only defensible observation ordering for the applicable source. Missing, invalid or refused data does not refresh a previous observation. Historical evidence is not live control authority. Publish absolute timestamps only; derive age and deadlines when needed, without stored relative age attributes or periodic age-only updates. Preserve older public compatibility attributes while required by existing consumers; do not introduce duplicate timestamp fields in new contracts.

**Exact archive checkpoint (30 November 2026).** The pinned BX Plus archive inspection in [CI 46368842467](https://github.com/npinguin/hass-Deltasol-KM2/actions/runs/46368842467/job/141680725256) identifies 21 controller and six input objects per EM, all `Sensor_*_Wert` definitions classified as abstract, not directly usable scalar measurements. The 19 catalogue relay slots have distinct `Status` (volatile), `ODrehzahl` and `Handbetrieb` (preferences) definitions; the catalogue includes slots beyond the current profile's supported controller outputs. For example, R4 has indices 2018, 2015 and 2019 respectively. None of those facts establishes equivalence to an HTTP relay percentage or the unit/encoding of a readable temperature child. The existing capture excludes abstract definitions except individually reviewed compound candidates. Keep that exclusion; do not synthesize readings or skip live control preconditions. HTTP packet spelling aliases are proven transport-representation equivalents, not active-parameter bindings. Further evidence must join exact readable native child/type/scaling and actual packet field definitions, then prove availability and conversion before enabling cross-source suppression/fallback.

**Independent packet layout cross-check.** The [textual BX Plus specification](https://github.com/rellit/resol-vbus-python/blob/master/spec/DeltaSolBXPlus.json) describes controller packet 0010/7112/0100 with temperature channels 1–9 at offsets 0–16 and factor 0.1, and actual pump speeds at offsets 40–44. It also describes a separate controller-emitted 0010/7113/0100 module-temperature packet, with six inputs per module, not a direct EM packet from 6651/6652. This third-party reference is corroborative packet-layout evidence only: it does not establish active parameter child encodings, physical EM ownership or equivalence to the gateway's actual field IDs. Do not alias these different packet routes or use percentage to infer mode. The exact archive test now enumerates input proxy children to investigate direct readable bindings. A lower gateway packet timestamp is withheld unless the snapshot timestamp also precedes the prior packet timestamp, and two consecutive valid polls on that same route show strict forward progress in both packet and snapshot time in the lower epoch. This is receipt-order recovery, not evidence of physical capture time; an ordinary delayed packet or absent snapshot timestamp is insufficient. Missing or failed polls discard pending lower-epoch evidence.

**First scoped equivalent binding.** The exact archive child results in [CI 46373974820](https://github.com/npinguin/hass-Deltasol-KM2/actions/runs/46373974820/job/141697075193) confirm Celsius/Fahrenheit volatile scalar children for the input objects, e.g. S1 indices 225/226, scale 0.1. Bind only previously observed controller S1–S9 broadcast fields (0010/7112/0100, 000–016 offsets, two-byte scalar field IDs) with compatible temperature unit and exact pinned BX Plus changeset. Runtime requires the matching catalogue type/parent/storage/index and positive correlated live read; never resolve through an ambiguous HTTP route or use a refused/invalid scalar. Healthy HTTP fields need no alternative read. A timestamped packet is stale if its gateway headerset time exceeds its packet time by more than two minimum scan intervals (10 seconds), or the same packet repeats beyond that interval from its original local receipt. This is gateway packet freshness, not physical capture age. Do not compare different clocks; unknown timestamps retain unknown freshness. Missing or demonstrably stale fields with positive current controller identity use one bounded existing read-only grant and the original HA sensor; the HTTP topology map stays untouched. The same retained observation carries actual VBus provenance and the prior HTTP packet watermark separately. Recovery selects HTTP again only when current valid evidence permits it. No inference for EM aggregate fields, relay percentage or HQM. During a bulk HTTP service outage, read-only temperature fallback is allowed only after a fresh independent gateway identity response matches the known serial and the VBus grant validates the expected controller address, layout and scalar bindings. Controls remain unavailable; historical identity is never write authority. If the identity endpoint also fails, no new fallback grant is authorized. The original engineering capture remains raw independent evidence, not a steady-state polling obligation.

### 5.3 Implementation responsibilities and sequence

| Step | Required outcome | Existing implementation to reuse |
| --- | --- | --- |
| 1. Canonical source normalization | Normalize HTTP and VBus at adapter exit into the same device/object/attribute contract with native source bindings. Reconcile in the existing runtime observation ownership, not a parallel model. | [deltasolapi.py](../custom_components/deltasol/deltasolapi.py), [parameters.py](../custom_components/deltasol/parameters.py), [configuration.py](../custom_components/deltasol/configuration.py), [catalog.py](../custom_components/deltasol/catalog.py), [coordinators](../custom_components/deltasol/__init__.py) |
| 2. Uniform HA projection | One native property projection for proven equivalents; native device and state classes, units, options, constraints and actions, plus EN/NL/FR/DE names using existing translation keys/placeholders. Preserve user names, device/entity IDs, automation references and Recorder history; unknown vendor names remain intact. No destructive deduplication or language-dependent IDs. | [sensor.py](../custom_components/deltasol/sensor.py), [configuration_entity.py](../custom_components/deltasol/configuration_entity.py), existing native platforms and translations |
| 3. Intelligent discovery | Reuse already observed HTTP read-only properties before VBus probing. Discover missing attributes, alternate routes and actual writable capabilities. Eliminate only proven redundant reads and projections; retain necessary live permission, dependency, applicability and readback evidence. Revalidate on source/layout/identity change, missing or conflicting evidence. | [discovery.py](../custom_components/deltasol/discovery.py), existing inventory/profile contracts and scoped refresh |
| 4. Connection reuse by default | Use the existing HTTP client/session and VBus read connection reuse by default. Preserve explicit existing user options. Bound idle/reconnect, serialize lifecycle, close resources on setup failure/unload, release VBus grants after each operation, keep independent write verification. HTTP TCP pooling is separate from authentication reuse: retain per-poll login until authId lifetime and rejection/recovery behavior are established. | [deltasolapi.py](../custom_components/deltasol/deltasolapi.py), [parameters.py](../custom_components/deltasol/parameters.py), [vbus.py](../custom_components/deltasol/vbus.py), native options/setup/unload |
| 5. Observation reconciliation | Select the most recent valid comparable observation, retain alternate source bindings and evidence, distinguish capture from receipt and mark unknown/stale/unavailable truthfully. Use one native property value and existing history. | Existing telemetry and parameter observation reconciliation; no new persistent store |
| 6. Priority-based refresh | HTTP bulk first for available observations; schedule VBus only for missing, due, dirty, recovery or independently required attributes. Suppress slower redundant polling while preferred coverage is sufficiently current and reliable; restore alternative reads when evidence expires or fails. Keep bounded fair progress for static settings, selectors, dependencies, discovery and weekly references. | Existing coordinator, scoped refresh, grant/batch planner and object dependencies |
| 7. Targeted controls | Prioritize authorized object/attribute operations between safe grants; read exact live preconditions, write via the existing VBus owner, verify targeted readback and publish immediately. Invalidate only affected dependent properties and complete their targeted live reconciliation before a successful blocking native action returns; never substitute cached HTTP data for required live authorization/readback or replay uncertain writes. | Existing native action methods and dependency invalidation |
| 8. Resilience and continuity | Recover from failed/partial reads, timeouts, connection loss, restart and identity/layout changes. Retain history, settings, user configuration, safety and independently supported HTTP-only operation. Fallback only between verified equivalent routes; no guessed state. | Existing recovery, checkpoint and HA registry lifecycle |
| 9. Qualification and release | Complete the entire agreed batch, pass targeted developer checks, then qualify the exact feature-complete candidate on real isolated HA and existing protocol peer; release 1.2.20 TEST only after all gates pass. Site performance and physical acceptance remain distinct. | [tests](../tests/), existing validated publication workflow and retained exact 1.2.19 rollback artifact |

The sequence is logical, not a new requirement register or separate development branches. Reuse current scope and cases DS-REL-01–07, DS-PAR-01–05 and DS-UX-05; preserve earlier functional contracts. Broader dashboard redesign remains deferred.

### 5.3.1 Maintenance guide

**Current development: 1.3.4, issue #19 / PR #29.** The current README development acceptance contracts remain authoritative. The pinned published 1.3.3 TEST artifact in `tests/qualification-inputs.json` is the rollback and comparison baseline. Earlier release evidence in this document is historical, not current qualification.

| Responsibility | Where to work |
| --- | --- |
| Native identity and typed object/property contracts | [configuration.py](../custom_components/deltasol/configuration.py): `DeviceIdentity`, packet identity, `Setting.object_key`, `ConfigurationCapability`, typed dependencies. These are contracts, not a second registry. |
| Controller knowledge | [bx_plus.py](../custom_components/deltasol/bx_plus.py): exact BX Plus 2.08 packet semantics, reviewed VBus candidates, typed settings and weekly owner definitions. [catalog.py](../custom_components/deltasol/catalog.py) binds them to the verified local archive. |
| Observation, refresh and actions | [parameters.py](../custom_components/deltasol/parameters.py): `ControllerProfile`, `RelayDiscovery`, `RefreshScope`, existing planning helpers and `RelayParameters`, the single serialized VBus owner. [__init__.py](../custom_components/deltasol/__init__.py) contains the HTTP and parameter coordinators. |
| Transport and engineering capture | [deltasolapi.py](../custom_components/deltasol/deltasolapi.py), [vbus.py](../custom_components/deltasol/vbus.py), [discovery.py](../custom_components/deltasol/discovery.py). Capture is historical evidence; it does not create write authority. |
| Native presentation and evidence | [sensor.py](../custom_components/deltasol/sensor.py), [configuration_entity.py](../custom_components/deltasol/configuration_entity.py), native platforms, [dashboard.py](../custom_components/deltasol/dashboard.py) and [diagnostics.py](../custom_components/deltasol/diagnostics.py). Keep the existing HA entity and device registry as the owner of presentation identity and user preferences. |

**How the model works.** Native device keys use gateway serial, channel and address, independent of display names. A typed setting has a native owner through `object_key`; a mapped packet has a verified semantic capability and a separate exact transport route. Existing HA unique IDs are compatibility identities, not replacements for the semantic property. Keep measured output, configured mode, command, status and setpoint distinct. A known logical binding is not proof of present hardware. Unknown routes remain separate and visible; only proven equivalent routes share observations and presentation. Do not retire a historical alias or infer a new device from its label.

**Communication rule ownership (normative).** One rule, one owner; one state, one source of truth. No new scheduler, owner, transport, writer or store. The following boundaries apply to every change, not only the current release.

| Rule | Sole decision owner | Other components |
| --- | --- | --- |
| Cross-workload scheduling, P0–P3 admission, calibration eligibility, operational cadence and recovery orchestration | `DeltasolVBusCoordinator` in `__init__.py` | Call the same policy for reservation and execution. Revalidate under the existing lock before I/O; no independent priority policy in capture, benchmark or UI. |
| Semantic applicability, observation age, exact missing properties, dependency scopes and bounded grant packing | `RelayDiscovery`, `RefreshScope` and planning helpers in `parameters.py` | Supply named due work and its evidence; do not make cross-workload admission decisions. |
| Rolling explicit user load limit, cooldown, failure backoff, serialized transport and connection reuse | `RelayParameters` in `parameters.py` | Report legal admission timing; optional deferral is not a transport failure. Calibration occupancy is evidence, never a cross-workload capacity cap. |
| Wire-level acquisition, verified fresh offer, read/write and correlated release | `VBusSession` in `vbus.py` | Never bypass positive protocol/identity checks or replay an uncertain write. |
| VBus calibration evidence, verified spacing/batch/idle profile and context validity | `VBusPerformanceTest` in `discovery.py` | Supply compatible verified parameters; no second scheduler or transport. |
| Inventory cursor and observation commit | Existing scoped discovery generator in `parameters.py` | Advance only for completed work; preserve unexecuted demand and previous valid timestamps. |
| Engineering capture checkpoint and progress | `ConfigurationCapture` in `discovery.py` | Request grants through the existing coordinator and transport; never authorize writes. |
| Independent HTTP polling, renewal and recovery | `DeltasolHttpCoordinator` and its existing `HttpTiming` evidence model | HTTP and VBus schedules remain independent; do not derive one from the other. |
| Native API, diagnostics and presentation | `DeltasolApi`, diagnostics and native entities/dashboard | Forward existing contracts and report observed state; no alternative policy, I/O or invented authority. |

**Admission and progress contract.** P0 commands and exact readback/recovery precede P1 known writable/adaptable controls, P2 missing measurements, and P3 optional discovery/capture/calibration. Share the coordinator's calibration eligibility rule between startup, routine reservation and grant execution. Use the actual transport budget at admission, not a stale diagnostic wait reason. Keep execution-time safety checks even when planning already validated eligibility. A budgeted routine grant that is not admitted returns control to the existing coordinator instead of waiting for a rolling window to expire. Keep completed observations and their timestamps; defer rather than fail. For a partially planned inventory turn, its existing snapshot records only the unexecuted names and proposed next cursor. Replan those names against the current owner/layout and live conditions without repeating the completed selector planning grant; commit the cursor only when the outstanding turn is attempted. A higher-priority read or action may run meanwhile without being overwritten by historical planning data. P0 and necessary recovery keep their existing safety and admission contract. No separate queue or persistent continuation store. P3 progresses in spare admitted capacity; a configured limit that cannot support all offered work cannot imply a guaranteed refresh deadline. Test limited capacity, re-admission, competing control/measurement work and genuine partial observations; do not claim a physical latency guarantee or invent capacity. Preserve the existing scope, deadlines, identities and release gates.

**Operating cadence and optional work.** Split a mixed admitted control/inventory turn at the existing grant boundary: publish P1, execute still-needed P2, then the bounded P3 rotation. Do not mix optional selector planning into a due control's measurement or let it delay publication. Use only actual completed routine operating grant costs and current effective transport spacing; absence of a scalar calibration profile is not absence of normal workload evidence. The two measured cohort cycles carry target interval and service cost in the existing ephemeral coordinator state; exact controller/layout, live member identities, effective spacing and configured load limit bound their applicability. Use the existing provisional scheduling margin, limited by measured service cost and the interval, to start before observation expiry. Preserve the native load gate and fault cooldown. The scalar timing profile still requires its own independent proof. A successful alternative measurement is not an HTTP outage or a blanket calibration block; real pending P2 demand retains priority. Do not infer bus capacity or physical freshness from cached values or a lower grant count.

**Read-demand completion.** The typed `Setting` contract owns applicability. An exact positively observed false installed or read dependency (including an explicitly unassigned actor) disproves that variant; alternatives must all be disproved before a named property becomes inactive. Missing/refused evidence is unknown, not inactive. Action-only requirements cannot withdraw a readable deactivation control. The coordinator consumes a demand on fresh readback or positive inapplicability, retains historical identity and continues read-only recovery for unresolved evidence. Do not retry a disproved contract as a transport failure or suppress its future rediscovery: periodic inventory or a positively changed dependency must re-admit it. The shared native external solar-output removal/restoration scenario is a developer regression and an exact packaged acceptance case.

**Bounded property recovery.** Count consecutive completed but unresolved configuration-property observations in the existing runtime discovery snapshot. Three such attempts suspend immediate recovery of that property, not the controller; entity attributes expose `retry_count` and `discovery_status` while observation quality remains honest (unknown/read refused, not falsely inactive). A successful read or proven inactive contract resets the count; a positively changed dependency or verified action re-admits the affected property. Existing bounded periodic inventory also rechecks suspended properties, without a separate timer or queue. Do not count unattempted/deferred work, or use property suspension to bypass transport failure recovery, uncertain-write reconciliation, permissions or live write validation. Preserve identity and historical evidence, and never mark a failed read successful.

**Normal operation.** HTTP bulk data is reconciled first. Structural mapping is recomputed only when the relevant packet metadata changes; values, quality and timestamps remain live. The parameter coordinator chooses named due properties, relays, affected object dependencies, bounded selector/static rotation and fair recovery using the existing scope and grant planner. Reuse immutable profile information and same-grant evidence where proven safe, never cache live authority across grants. The HTTP coordinator owns its source renewal and comparable window evidence; VBus commissioning owns grant attribution and verified profile evidence. The VBus coordinator alone schedules that work, independently of HTTP timing. Prefer improving that flow to creating new polling classes or another canonical store. On an action the existing owner validates live identity, exact indices, conditions and requested value, performs the intended mutation once, verifies readback, and reconciles affected properties before successful completion. Failed reads retain honest historical evidence; uncertain writes are not replayed.

**Maintenance and closure.** For a new verified binding, start with the profile contract and independent packet/archive evidence, preserve existing entity IDs, then extend the existing regression and native HA journeys. Avoid a new profile framework for hypothetical controllers. Full RPT import/restore and additional controller implementations remain future work as already documented in the README. Keep every agreed existing function and acceptance case; no broad UX redesign in this batch. The current [PR #29](https://github.com/npinguin/hass-Deltasol-KM2/pull/29) and issue #19 hold exact development and performance evidence. Known unresolved mappings and physical installation acceptance must be reported separately from qualified runtime behavior.

Close the improvement when the existing agreed functional scope, identity, negative/recovery and documentation checks are demonstrably satisfied. Stop speculative optimization; retain measured performance gaps explicitly without changing the existing goals or release criteria. Run the existing full packaged native HA lifecycle only on the feature-complete tree; verify the exact pinned predecessor upgrade/rollback and promote the qualified ZIP through the existing authorized workflow. No second CI pipeline or repeated qualification of identical bytes.

### 5.4 Acceptance and proof boundaries

| Journey / existing cases | Required proof for 1.2.20 |
| --- | --- |
| Observe and discover (DS-REL-01/03/04, DS-PAR-01/02/05) | Proven equivalent HTTP/VBus property has one semantic identity and projection; correct source mapping and timestamps, no duplicate steady-state VBus reads. Similar labels, equal values, different modes/setpoints, distinct devices, unit mismatch, unknown mapping and stale/failed HTTP must not cause false merging or suppression. Show actual traffic reduction and bounded recovery. |
| Transport and refresh (DS-REL-01/03/04/06, DS-PAR-05) | Verify HTTP pooling/reconnect/cleanup on supported gateway families and VBus reuse/default/explicit opt-out, actual grant release and independent write verification. Compare request/grant/connect counts, response latency, freshness, startup and recovery against 1.2.19 under equivalent workloads and production pacing. Measure five-second operational observation cadence for a representative healthy local workload; report actual limits and misses, not a configured timer or accelerated peer as proof. |
| Operate (DS-REL-02/03/06/07, DS-PAR-03/04/05) | Targeted native read/write/readback and dependency reconciliation at blocking service completion, local controller changes, shared weekly references, permission/identity/constraint rejection and uncertain write recovery without replay. Demonstrate consecutive valid native actions without intervening sleeps/refreshes; measure control completion latency under discovery and background polling. |
| Native user experience and lifecycle (DS-UX-05, DS-REL-04/05, DS-PAR-02/05) | Native HA metadata and EN/NL/FR/DE projection, unknown-label fallback, user naming/IDs/history/settings and automations retained through reload/restart, offline recovery, partial source failure and upgrade from exact 1.2.19; optional dashboard remains a read/control consumer under existing permissions. Verify rollback and separate physical acceptance. |

**Native control completion contract (owner clarification, 30 November 2026; DS-REL-02/03/06/07, DS-PAR-03/04/05, DS-UX-05).** One pattern for manual relay modes, scalar selects/numbers/switches and weekly text/reviewed actions. The dashboard delegates to the same native owner; it does not introduce another writer. Validate exact live identity, applicability, permissions, current contract and requested value; execute at most one intended mutation (save only when required); confirm correlated readback and independent reconnect for persistent writes; reconcile only affected properties using the existing serialized owner and dependency contracts; publish the verified native state and complete the blocking service only after the healthy affected controls are usable. The no-op path preserves identity, unrelated observations and polling deadlines without unnecessary dependent invalidation or save. Relay readback is the verified mode, never inferred output percentage. An inactive or unverified control remains unavailable, with retained history distinct from live authority. A communication/identity failure may invalidate the affected channel; a local property failure must not invalidate unrelated healthy observations. A verified mutation followed by failed dependent reconciliation is not an uncertain mutation or a reason to replay it, but must not be reported as a fully successful operational action. Report incomplete reconciliation explicitly and recover read-only. Periodic polling handles external changes and failure recovery, not routine completion of a successful action.

**Acceptance design and ownership.** Extend the existing developer/native regression scenarios first, rather than discovering action-completion failures only in the packaged upgrade. Keep the existing source protocol, exact archive/typed contract and safety tests. Use the actual HA service and independent protocol peer for representative journeys; preserve the complete native semantic matrix and artifact install/upgrade/restart/rollback gate. For a healthy local workload, test reciprocal minimum/maximum bounds, relay Off/Auto restoration and no-op, flag enabling/disabling with dependent Number/Select creation, display-unit changes and existing identity, weekly references and reviewed permission/competing edits, independent unaffected relays and HTTP sensors, and commands during capture/polling. Immediately after each successful blocking action, assert target readback, applicable dependent availability/values, actual peer write/save counts and unchanged unrelated authority. Invalid, stale, refused, unavailable, identity-changed and unauthorized actions must not mutate; failed post-write readback or dependency reads must not trigger replay. External changes may be awaited through normal polling, with an explicit target observation and bounded recovery; do not use that wait to conceal delayed action completion. No sleeps, manual refreshes, retries of writes or HA task-drain barriers as a substitute for action completion. Distinguish accelerated loopback semantic checks from production-paced latency, grants, connections and recovery; retain the five-second operational observation objective, record actual misses, and compare equivalent workloads. The physical gateway cooldown, contention and real installation latency remain explicit limitations; do not invent a hard write-latency guarantee from a configured polling interval. The test must distinguish a known inactive control from an unverified one and a verified write with incomplete dependent reconciliation. No new test framework or requirement register.

**Test design alignment (owner-approved correction, 30 November).** Reuse the independent protocol peer and the same native scenario functions in targeted developer and packaged qualification runs. DS-PAR-03/04/05 and DS-REL-02/03/06/07: shared HQM enable/dependent scalar and EM reciprocal bounds/Off–Auto journeys assert immediate native target and dependent state, registry ownership, unrelated live state and per-action write/save deltas. Developer scenarios restore their fixture values; the packaged matrix retains its established subsequent state and lifecycle coverage. A successful scoped read must not conceal a failed grant: retain verified mutation and unrelated observations, queue read-only recovery, report incomplete reconciliation explicitly. Native newly applicable enabled entities must actually be registered and published before successful completion; intentionally disabled registry entities do not block completion. Use a bounded event-driven native state/registry readiness check, never a global HA task drain. Preserve the existing source protocol, catalogue, safety and full qualification gates. Accelerated semantic tests are distinct from production-paced action/observation measurements.

**Shared dependency scenarios and rejected-action reconciliation.** A verified scalar selector observation supersedes its older scheduling hint; it never creates write authority for another property. A rejected request sends no mutation and revalidates the affected properties through the same bounded read-only completion path, preserving unrelated authority; the original rejection is still reported. An explicit refusal or layout mismatch on an affected previously confirmed property is not successful dependent reconciliation. Preserve the verified target, withdraw the unconfirmed dependent, report the partial outcome, and demonstrate autonomous read-only recovery without replay. Prove these boundaries with the same native HQM fault, unit-variant and weekly enable/disable scenarios in developer and packaged runs; native actions must finish before state checks, while normal polling may be awaited only for external change/recovery. The reviewed weekly permission, competing-edit, packed-write and lifecycle cases remain in full qualification.

**Scheduler and performance evidence.** Use the existing bounded object recovery queue for explicit read refusal of a previously verified property. Preserve successful sibling observations and the specific negative read reason; an unverified catalogue entry or known inactive property does not create persistent recovery demand. Keep production grant pacing and the existing owner. The existing native developer benchmark must renew every initially live operational property in its 16-second representative window, reporting missed five-second intervals rather than claiming a hard universal bound. The exact predecessor and candidate qualification already share the same initial commissioned fixture and no-op contention case; reuse the same sampling function for a 65-second ordinary scheduling window on the exact same initially verified property IDs in each artifact. Record grants, connections, reads, lookups, mutation counts (zero), renewed/unrenewed properties, unavailable observations, per-property peak/end age and observed gaps. An empty set of completed intervals is not zero latency; report it as unknown. Do not equate this controlled peer comparison with site performance.

**Native source continuity and developer gate separation.** A known exact temperature route with missing, stale or invalid numeric evidence may use the proven read-only alternative; a conflicting current route, incompatible unit or ambiguous alias must not be masked. Reject nonnumeric temperature scalars at the existing source reconciliation boundary; do not infer a new route. The same native fallback scenario (healthy suppression, missing/refused/invalid/stale data, conflicting units, independent identity failure and recovery, stable entity, no mutations) runs on the developer and exact packaged candidate. Source run 46437328799 passed the source regressions and vendor archive on both Python versions, HA 2025.5 smoke/restart, and HA 2026.11 HQM, unit, weekly and partial-readback native journeys; it timed out in the aggregate 90-second archive test before the EM and cadence checks. Split the already existing HA 2026.11 developer smoke into bounded restart/transport and archive/native-contract invocations using the same installed bytes and persisted small checkpoint. The archive invocation has a separate 180-second internal / 210-second process budget (observed startup/archive/actions already used 90 seconds, remaining production-paced pump actions, 16-second cadence and fallback must still execute). No change to physical protocol deadlines, retries, performance criteria or release qualification; no new workflow.

**Weekly reference uncertainty and no-op proof.** A prior verified shared program owner remains a bounded read-planning candidate when its current reference is unavailable. Reobserve its reference before projecting the program. An unresolved reference withdraws the affected program rather than presenting a silently incomplete owner set; explicit inactive conditions remain inactive. Retain the last observation and recover via the existing failed-object queue, never replay a write. The source regression covers refusal and recovery even with a negative current selector hint. Run 46439131458 on dc12687 passed both source matrices (285 regression, 42 archive tests), HA 2025.5 startup/restart, HA 2026.11 stored restart/transport, all five shared action scenarios including pump bounds and Off/Auto (26 grants, 38.75 s for seven production-paced actions, 1.54–6.18 s per action). The archive test then failed an asynchronous timer-handle identity assertion; normal scheduled polling can replace this handle during a wire await. Check the synchronous native publication boundary instead, with exact unchanged fixture capabilities, deadline and mutation counts. Cadence and remaining fallback assertions were not reached. No product performance guarantee or release qualification is inferred.

**Final developer evidence and naming continuity.** Exact-head run 46443271878 on 511c26a passed all developer gates, both actual HA versions and the complete shared action, recovery and source fallback scenarios. Archive 133 grants/184 controls/13.22 s accelerated; production-paced pump actions 1.54–6.19 s, rotation three grants/3.22 s; ordinary 16 s sampling renewed 13/13 operational properties, 45/48 intervals within five seconds, worst 9.34 s, no unavailable properties. Five seconds remains an objective, not a universal bound; exact predecessor comparison remains in qualification. The existing peer supplies the exact vendor label Temperature S1, previously left untranslated by the numeric-channel matcher. Include that explicit S-number variant only with a temperature unit, retain unknown-label fallback, and check actual native HA locale changes EN/NL/FR/DE via reload, stable registry IDs, default labels and user entity/device names with no bus I/O in HTTP-only operation. The existing exact baseline/upgrade/restart/rollback identity check includes user-customized HQM sensor/device names and device ID. No new framework, renaming migration or ownership change.

The published 1.2.19 TEST is the rollback/reference baseline, not evidence of these new outcomes. At the architecture update, the development candidate only contains initial scoped relay refresh and HTTP source/timestamp projection work; automatic source equivalence, communication reduction, uniform VBus provenance, default HTTP pooling and the five-second target are not yet demonstrated. Use exact-head developer/qualification results in PR #22; no release from Draft or before Feature Complete.

## 6. Historical implementation direction for V1

The original approved V1 functional scope was DS-PAR-01–05 in issue #10. This historical plan is retained as research traceability; the active 1.2.20 direction is section 5. The table below describes how the research changes the implementation approach, not a new requirement register.

| Step | Required outcome | Acceptance evidence |
| --- | --- | --- |
| Reconcile evidence | Match the pinned and supplied archive members; finish native menu, storage and dependency analysis | Exact artifact fingerprints, reproducible mappings, explicit unresolved cases |
| Correct catalogue | Read size attributes and inheritance consistently with RPT; retain genuine metadata provenance | Exact archive tests for all 357 daily definitions, storage default, inherited scaling/quantization, conflicting and malformed declarations, no unverified write grants |
| Complete discovery | Prioritize selectors, exact topology and installed assignments, preserve full safe readable inventory, distinguish unresolved values | Native IDs, live applicability, bounded interruption/resume and snapshot comparison |
| Correct transport | Remove false atomicity assumptions; reconcile partial or uncertain writes and relay acquisition/release | Independent peer applies words immediately; stage failure, lost commit, reconnect, stale values and no blind retry |
| Complete native configuration | Verified schedule read/edit, relevant operating parameters and conditional Solar/heating/module functions | Live dependencies, 3 tube collector pairs and 10 exchanger unit-specific pairs, schedule ownership, native actions, exact readback and persistence; no duplicate writer |
| Qualify the full batch | Preserve existing 1.2.16 functionality and complete the agreed 1.2.17 scope | Exact candidate source gates, actual isolated HA lifecycle, actions, recovery, upgrade, restart and exact predecessor rollback |

The weekly editor must use the existing owner, validate complete days and ownership before any mutation and report the authoritative final state. A partial write is not success. A recovered state that differs from both the original and requested schedule requires explicit reconciliation; the UI must not hide the discrepancy. No new HA UI framework is required: select the smallest native HA surface that provides a genuinely usable schedule editing journey, and verify it end to end.

The order above does not authorize new feature implementation before the outstanding RPT analysis is sufficiently resolved. Keep the existing development batch and scope. Do not publish an incomplete TEST merely because the source checks pass.

## 7. Future support and upstream contribution

### V2: build on the same model

A future version can investigate RESOL's open-source protocol tooling (including resol-vbus-core) and other independently verified catalogues to broaden controller and firmware support. That is an extension of the same capability model and communication owner, not a second runtime or mandatory new dependency. The current V1 catalogue is firmware-specific; it does not prove generic support for all BX, MX or other controller variants.

Before enabling a new controller, identify its actual address and changeset, compare source provenance and conflicts, verify address/encoding/storage rules and test its semantic operations. Keep existing IDs, history, settings and offline local operation intact. Unknown firmware must degrade gracefully without disrupting telemetry or other independently supported capabilities.

### What makes this upstream-worthy

The intended contribution is an understandable and maintainable integration improvement backed by whole-stack research. It should be possible for an upstream maintainer to review the model, protocol assumptions, failure behavior and tests without using RPT or needing the original research environment. The existing upstream telemetry and supported gateway behavior must remain intact.

Keep HTTP improvements independently reviewable for upstream: minimal source metadata enrichment, native HA metadata/localization, and connection pooling without introducing a VBus dependency or replacing the bulk parser. Cross-source canonical reconciliation, extended parameter discovery, priority planning and verified controls build on that boundary in the fork. The contribution should explain what was learned, what code is reused, which existing assumptions were corrected and how each new capability is tested. Separate research facts, implementation changes and qualification results. Review license and redistribution rights before any third-party source, metadata or binary is included. This document describes independently established interoperability facts and contains no vendor binary, decompiled routine listing or private SET export. It does not assert a legal right to redistribute vendor material.

No upstream PR is submitted by this research document. Upstream review should follow completion and qualification of the agreed functional scope, with an appropriate reviewable change set and clear compatibility limitations.

## 8. Open research and proof boundaries

| Topic | Current conclusion | Evidence still needed |
| --- | --- | --- |
| Archive identity | Distinct DLL builds; identical XML/image; exact registered SHA, structural and relevant bulk instruction contracts verified | Remaining native function/relay predicates where required |
| Weekly mapping | Structure and VBus word-copy instructions verified in both builds; 50 usable programs | Native owner/menu gates and editor implemented; isolated HA and physical evidence pending |
| Bulk recovery | Native begin/stage/commit and storage helpers verified across both builds; direct mutation contradicts assumed rollback | Caller-side reconciliation implemented; independent HA and field recovery qualification pending |
| Persistent storage | Preference defaults and native deferred storage path identified; commit is not a durability receipt | Complete restart/reconnect proof, physical retention separately |
| Solar/menu applicability | Native SystemId decomposition, counts and 28-record lookup verified; dynamic mask bounds and 13 paired constraints confirmed; menu and transfer selection separated | Remaining variant/assignment attributes, native presence predicates and all applicable function contracts |
| Relay stability | RPT read recovery and Python session lifecycle compared | Actual recovery root cause and qualified regressions; supervised site acceptance separately |
| Overall product | Active development, not feature complete | Full DS-PAR-01–05 and applicable DS-REL journeys, exact qualified HACS bytes |

At the historical V1 research baseline, source CI passed; actual HA candidate qualification and publication were skipped because the PR was Draft ([pipeline](https://github.com/npinguin/hass-Deltasol-KM2/actions/runs/46130468050)). The last published TEST reported in the existing batch is 1.2.16. This document neither changes runtime code nor claims that the next release is complete.

## Appendix A — Reproducibility references

The following fingerprints identify the exact examined research inputs; the SET exports remain private.

| Artifact | SHA-256 |
| --- | --- |
| RPT ZIP (owner-supplied) | `23ae2e946848e78fb5a8e64f890379a595561a2d511c4b5a004b8ea0deec8974` |
| Extracted RPT Java archive | `f3415c06e8118572c7a5ccdb17ed2411f4719b439d4149282a455d58b3d581dd` |
| BXPLUS_2.08 ZIP (owner-supplied) | `385c12e6646c3aeb2efe45c24dd6b7b6f46fb179724408f24090bc44765f5b9e` |
| BX Plus DLL | `2e850d5a6764488efc4405f88c1249b1bbaae1cfead416c5edc95e91873f7e43` |
| bxplus_208.xml | `dcd82d53056e78b8a26209b9b4012f3b3787d12e2f835bf270cc7b616968ccd3` |
| BXPlus_208-Menu.xml | `5311e1a5c2da8fe606c8dc49093202e6607d93e1b51430e84a93d4a56ec6e60e` |
| Resol_BXPlus.png | `e70397a53ff8f09d79af19cb431e9f1b65e83af6f5cd4aafe35441e6bf3ee9c2` |
| Existing registered firmware archive | `1bcc59cac3d4176c68de255fced3b95840bada06db33b0bdae0cddb007a9f079` |

Native DLL RVAs below are inspection references, not portable entry points or a public API.

| Evidence | RVA / Java reference |
| --- | --- |
| Sorted parameter lookup and native hash tables | 0xb7673, 0xb778b, 0xb77d0 |
| JNI parameter read/write | nativeGetValuesById 0x7d79; nativeSetValuesById 0x7f88 |
| Storage byte serialization | 0xfe599, 0xfe4fa |
| VBus parameter handler | 0x4700f |
| Bulk begin / direct stage / commit | 0x476bf / 0x4785d / 0x477b1 |
| Storage dirty / lock-release and flush path | 0x1069f / 0xd4848 |
| Bulk expiration | 0x4d6f0 |
| Echo / range checksum dispatcher | 0x47657 / 0x47a4c |
| Native storage lock / deferred store scheduling | 0xd47c1 / 0xd4848 / 0x100d2c |
| Solar SystemId descriptor / callback | 0x150d18 / 0x23e7b |
| Solar SystemId split / recomposition | 0x23c60 / 0x23d2f |
| Solar topology table / exact and partial lookup | 0x123520 / 0x25c79 / 0x25ce0 |
| Native topology selection / attribute access | 0x2611c / 0x23d4a / 0x01c04 |
| Java menu and storage model | MenuSystemInfo.LineInfo, MenuValue, TypeInfo |
| Java transfer selection and import order | MX2Filter.initEditableValueInfos, getRelevantValueIds, postProcessOptionalFunctions |
| Java deferred storage model | Storage.writeStorage, StorageMX.writeStorage |
| Java read recovery | TransferSerial.getValueById |
| Native index / descriptor pointer tables | 0x183500 / 0x18afa0 |
| Configured collector/store counts | Allocation 0x2cec4 / 0x2ced2; context offsets 0x1185 / 0x1186 |
| Dynamic min / max helpers | 0x10cdec / 0x10ce24 |
| Weekly reference callback pair | 0x549ae / 0x54a34 (all 74) |
| Weekly allocation lookup table / lookup | 0x124320 / 0x372f4 |
| Weekly free count / allocator / UI entry | 0x37369 / 0x373c1 / 0x104ac |
| Weekly TTL refresh / clear / sweep | 0x378f4 / 0x37937 / 0x379a5 |
| Weekly native heating template | 0x1244b8; 42 verified reference IDs |
| Parameter selection and packed IDs | MX2Filter.getRelevantValueIndices |
| Java transfer lifecycle | Controller.readDataFromLibrary, writeDataToDevice, Controller$7 |
| Bus acquisition / release | AbstractVBusConnection.waitForFreeBus, releaseBus |

SET file block-header CRC verification used reflected CRC16 polynomial 0x8408, initial and final XOR value FFFF, over the six-byte block header. This is a description of the observed format, not a general guarantee of whole-file integrity.

### References

- [RESOL DeltaSol BX Plus operating and installation manual, document 11202383](https://www.resol.de/Produktdokumente/Alte_Montageanleitungen/11202383_DeltaSol_BX_Plus.monen.pdf) — operating function definitions and native timer range.
- [RESOL DeltaSol BX Plus manual beginning with firmware 2.07](https://www.manualslib.com/manual/2406566/Resol-Deltasol-Bx-Plus.html) — pp. 20–34, dotted system numbers and output/sensor allocation. The older manual's ordinal system numbers must not be used as exact 2.08 SystemId mappings. The online table of contents was accessible; individual page retrieval failed, so the binary remains the authority for the exact 28-record list and dynamic bounds.
- [RESOL VBus Core parameterization guide](https://resol-vbus-core.bugstu.be/guides/vbus-parameterization.html) — independent protocol/mapping reference; not proof of BX Plus-specific storage behavior.
- [Original RPT binary audit evidence](https://github.com/npinguin/hass-Deltasol-KM2/pull/18#issuecomment-7237378673) — native analysis, source fingerprints and limitations.
- [Configuration scope and acceptance](https://github.com/npinguin/hass-Deltasol-KM2/issues/10) — authoritative work scope.
- [Active development and qualification record](https://github.com/npinguin/hass-Deltasol-KM2/pull/18) — current implementation and remaining work.

Maintain this research note when new evidence changes a conclusion. Keep actual work status and release decisions in the existing issue and PR, rather than turning this note into another project tracker.

### 4.37. Native function selection and flow thresholds

The supplied 2.08 DLL selection editor at 0x2397a uses the Type 6 function's native Nr (record +0xbd), not its physical slot. Runtime at 0x16d47 iterates the arrangement registry and tests the same Nr bit and status 10. DHW suppression at 0x1dd81/0x1dda2 and circuit supplementary heating at 0x19add/0x19afd consume the mask without modifying it. The editor iterates seven entries; the runtime scans sixteen. The existing configured mask is validated against all observed runtime Type/Nr pairs, rejecting duplicate or unknown ordinals. The Type 11 internal return mixing bit at 0x15dd9 selects internal circuit coordination or the external adjustment clock (0x15df9); the runtime 0x15e43–0x15eb0 indexes the internal circuit registry directly. Selected circuit Nr must match its registry slot, and sensor/actor assignments and heating mode must be present. External adjustment clock maximum 1380 minutes is confirmed at 0x5f576. All 39 switches preserve the existing selection and recheck it before writes.

The former menu inventory omitted 32 abstract flow threshold parents. XML identifies FlowProxy and FlowSelector 61; native parent callbacks 0x4f559/0x4f5e8 select the unit representation. Editors 0x5ebf2, 0x5ec9f, 0x5ed4c and 0x5edf9 support raw increments 10 and 1. Reciprocal dynamic bounds 0x83002/0x83079 and 0x83135/0x831ac enforce one raw unit separation in either unit. Expose both units through the existing parent/child contract, only with active Type 9, existing enabled flow predicate, and assigned flow sensor/output. No unit or sensor assignment writes. No extrapolation to other abstract flow proxies.

Open lifecycle evidence: the function-block flow enable bit is read in sensor registration setup at 0x14e1c–0x14e54. DHW pump flag is read in actor setup at 0x1dabc–0x1dad7, preheat valve at 0x1eb0e–0x1eb29. A scalar preference write must not be presumed to re-register sensors or actors. Keep these and room option registration open until the native update transition is verified. No physical operation or qualification claimed.

### 4.40 — Heating circuit activity and native manual overrides

Main heating-circuit activity is the ordinary activity mode (descriptor flags 7; native evaluator at 0x1979b). The seven existing circuits use the same 0/1/2 preference contract as the other installed functions. Enable checks the current pump, flow sensor, mixer pair, system, regulation, room evidence where required, cooling inputs/output and configured timer; external switch additionally requires its assignment. Disabling leaves Type, Nr and settings intact. Manual modes are distinct volatile native parameters: six shared heating demand/pump/valve editors at 0x25333/0x25367/0x2539b set the binary-output editor mask; four analogue output editors at 0x252ba enable Min/Max only with speed control. The existing owner serializes 0x0200 and reconnect readback. Shared manual mode requires the live actor/physical assignment; analogue manual requires a positive physical role. No assignment or persistent preference is changed.

The scalar VBus branch at 0x471ad invokes 0x10acb3, which checks the high descriptor word bit 0, captures the old value, writes via 0x10aa96, builds the editor context and calls its +0x5c callback with old/new at 0x10ada0. This is positive evidence that the six shared activity descriptors (0x10007) can invoke their own transition through VBus, unlike generic Boolean flags. Their six 52-byte wrappers have identical normalized SHA256 5d5f9fc28f3b333a17f0b8f675e830870e80ac6a92a2e4743dd2a968bb44d533 (relative call displacement and callback address zeroed). They call the group registry add/remove paths (0xfaaa4/0xfab39); removal includes an indirect callback at 0xfaca4. Until removal and re-add are proven to preserve all assignments and identity, these six activation parameters remain open. Fernzugriff, supplementary installation flags and solar allocation flags also remain open; their setup path may reset assigned references. No forced reinitialization is authorized.

The registered archive independently confirms all 135 names in the 18-family remaining V1 menu review. Run 46161048483 reports 120 generic Boolean descriptors sharing the same editor pair (RVA 0x4e624/0x4e6e6), six descriptors with change-callback flag 0x10007, seven remote-mode descriptors with flag 7 and distinct editor pair, one heat-exchanger activity descriptor with flag 7, and one solar startup-pulse descriptor with flag 0xf. Of the 120 generic descriptors, 99 have the previously identified registration lifecycle dependency; the other 21 still require individual native transition analysis. The 99 and six now have specific diagnostic reasons (registration transition and deallocation preservation unverified). Both remain in the pending semantic review, not excluded scope. Descriptor layout and editor flags alone do not authorize a write. No direct storage-reference or deletion-callback proof is claimed from this inventory.

### 4.41. Native storage and the next operational contract

The owner-provided RPT 2.02 installer was extracted without execution from RPT.zip; its BXPlusFilter.postProcessOptionalFunctions again confirms the ordered Type=0, Nr, restored Type sequence for complete imports, not a safe generic option-change transaction. The original private AquaFire SET has 107/107 valid six-byte block-header CRCs and contains exactly one tagged hash for every one of the 135 remaining reviewed preferences. The startup-pulse scalar is within its exact XML range; the seven remote mode scalars are in 0..2 and the remote flags are Boolean. No private configuration values or vendor bytes are committed. The separate BX Plus ZIP was not mounted locally in this session; the existing CI independently uses the registered exact archive.

Registered firmware run 46162325123 confirms Solar_Losreissimpuls at index 3438 as an ordinary numeric expert preference, unit seconds, XML range 10..300, no declared quant. Its editor at 0x6b972 calls the shared integer editor 0x4fef6 and sets the lower/upper bounds via the same native helpers used by other numeric editors (0x10c124/0x10c152). The candidate native Number must use that editor's proven increment, only on a positively installed solar collector/output and active assigned store, with the existing serialized save/reconnect/readback transaction. It changes a stored startup duration, not a pump command, topology or safety setting. Exact firmware/source tests and independent HA peer must establish the behavior before release.

The exact remote mode editor at 0x6619f sets range 0..2; XML labels are BAS, Fern, App (firmware 2.07+ manual 11213896 pp68/71). BAS/Fern have separate native sensor references at 14047/14051 plus stride 495; the native translation around 0x34925 explicitly checks remote enable and mode 2 (App). Mode-dependent sensor registration must be resolved before offering remote-mode or enable writes. The heat-exchanger circulation activity is permanently hidden by the exact menu mask Never; its unusual native nonzero test remains unresolved, not silently excluded. Shared heating callbacks resolve to registered entry points and call their own registry helpers; assignment preservation is not yet established. No physical change, scope cut or new runtime owner.

### 4.42. Registry transition continuation — exact registered build

Continued the unresolved call graph in §§4.38/4.40, not the already established RPT/SET analysis. The exact registered firmware source runs 46162889807 and 46162989395 passed all four source gates. The three shared heating activity transition helpers are at RVAs 0x7194, 0x7618 and 0x773f, respectively. Each branches on the new value: nonzero calls 0xf9e38 (registry add); zero resolves the existing record via 0xf9563 and calls 0xf9ecd (registry remove). Both native instances of each class call the same helper. The allocation wrapper invokes 0xf816a. This verifies an actual registry mutation, not a generic on/off preference. The group number is 4; the three type values are 1, 2 and 3. The registration allocator writes group/type fields at registry offsets 0x3a0 and 0x3fa.

Removal resolves the descriptor index through 0xf6540, obtains the descriptor from the registry pointer table, checks its deletion callback at descriptor +8, derives the instance through 0xf6758 and invokes the indirect callback at 0xfa038 before calling the finalizer 0xf722f. The native registry owner is returned by 0x144a at registered image RVA 0x31a020. The exact type-specific descriptor initialization and deletion callback targets are still not established; neither callback effects on stored actor/sensor refs nor preservation of identity on re-add can be inferred from this common path. Next, trace references to the registry owner and descriptor registration, resolve group 4 types 1–3 to the actual callback pointers, then follow writes to stored parameter references. This is the remaining evidence boundary for the six activation controls.

The registered build's explicit setup entry calls 0x35263 at 0x2c18 followed by translation 0x34e20 at 0x2c23. The periodic entry at 0x2c58 invokes only translation 0x34e20; that routine calls the domain translation functions. This independently corroborates the split in §4.38. The full setup invokes an indirect staged routine at 0x3529e. Follow the staged callback selection rather than inferring that periodic translation performs registration. The 99 registration-dependent preferences remain pending; no scope exclusion, forced reset or assignment replay. The exact source test now asserts the known direct and indirect call edges, replacing the temporary objdump probe (no new dependency, workflow or runtime change). No new write authorization, qualification or physical operation. Prior functional head 3d363ec all four source gates PASS, 2154 bound / 134 pending.

### 4.43. Batch 1 — 64 native hardware allocation flags

The exact registered archive was analyzed as one block (run 46163703441, 36 exact archive tests PASS; temporary probe Ruff formatting failed, removed in the final source). All 64 persistent Boolean records have identical per-family Type-relative pointer offsets and exact index strides (251 arrangement / 151 heating). These are not missing scalar decoders. Native setup reads the following bits and calls the indicated shared registration routines:

| Family (16 instances each) | Record offset / bit | Actual companion | Native setup call RVA |
| --- | --- | --- | --- |
| Solid fuel mixer | +0xc9 / 5 | Relais2_Nr and Relais3_Nr | 0x137b5, 0x13846 → 0x108b3 |
| Function block flow predicate | +0xca / 4 | SensorVolumenstrom1_Nr | 0x141dc → 0xff84 |
| DHW loading pump | +0x56 / 2 | Relais2_Nr | 0x1ce5f → 0x108b3 |
| DHW preheat valve | +0x56 / 6 | Relais2_Nr | 0x1deb1 → 0x108b3 |

The sensor helper at 0xff84 checks the enable argument at 0xffcf; on disabled or invalid assignment it clears the stored nonzero sensor reference at 0x10054 and calls the dirty-store helper 0xd3c61 at 0x1006d. The common actor helper 0x108b3 checks the enable argument at 0x10919; disabled or unusable actor goes through 0x1099c, clears the actor's stored 16-bit role and two physical output numbers (0x109a7, 0x109b1, 0x109ba), marks that record dirty at 0x109d6, then clears the function's stored actor number at 0x109de and marks it dirty at 0x109f7. This is direct static evidence of configuration loss when a disabled option is applied through native setup, not merely an unknown callback. No evidence that a generic scalar write performs the necessary native allocation or preserves those assignments.

Issue #10 / DS-PAR-03 already requires read-only installed-program mapping and hydraulic topology. These four families are therefore positively classified as native hardware allocation, not ordinary operational switches. Their readable values and metadata remain in Discovery; the existing supported mixer, flow, DHW and preheat operating controls remain unchanged. Diagnostics now gives native_registration_clears_assignment, with all 64 instances covered by exact catalogue/pointer/callsite assertions and source regression. No new writer, reset, forced setup or assignment restoration; changing physical topology remains native commissioning. This resolves the semantic classification of 64 entries without claiming 64 new writable controls. 2154 bound; 70 still open in the operational semantic review (35 room options, 21 other flags, seven remote modes, six shared activation, one hidden activity). Overall agreed V1 is not Feature Complete. No HA qualification or site operation performed.

### 4.44. Final batch — 70 native configuration choices

The remaining 70 menu entries were joined to their exact registered descriptors, record-relative layouts and actual code paths in source archive runs 46165149974 and 46165283625 (36 exact archive tests passed; temporary analysis probe formatting failed and is removed). The existing approved DS-PAR-03 distinguishes all operational controls from read-only installed-program mapping, hardware topology, protection and hidden native implementation. No reduced TEST or new architecture is proposed.

| Native family | Count | Verified role and reason |
| --- | ---: | --- |
| Room thermostat Option | 35 | 7 circuits × 5 rooms. Record +0x2b/+0x3f/+0x53/+0x67/+0x7b bit 0 controls relay registration at 0x17ed4/0x17f18/0x17f5c/0x17fa0/0x17fe4 through 0x108b3; reference offsets +0x1c/+0x30/+0x44/+0x58/+0x6c. Disabled setup clears assigned actor as in §4.43. |
| Supplementary heating ONachheizung | 7 | Record +0x136 bit 4 gates actor references +0x12 and +0x82 at 0x17e40/0x17e90, same destructive registration helper. Existing supplementary heating operating mode and parameters remain supported. |
| Solar forward/return sensor | 2 | Stored bits 4/5 at 0x323f80, selected reference 0x32393c/0x32393d; 0x2c021/0x2c05e call 0x10082 → 0xff84, the same sensor cleanup path. |
| DrainBack booster | 1 | Installed optional booster actor, setup at 0x2ff92 tests +0xc bit 0 and calls 0x108b3 at 0x2ffaa with reference +4; native periodic translation reads bit at 0x300c3. Existing DrainBack operational timings remain supported. |
| Remote enable and BAS/Fern/App mode | 14 | Two separate physical source references +0x85/+0x86, enable bit at +0x138 and selector +0x126; setup 0x174d6–0x17579 selects physical or virtual App input; translation 0x1860a–0x18689 uses same 0/1/2 cases. These are input source configuration, not the existing native heating operating mode. No claim that source change preserves hardware assignment. |
| Shared demand relay/analogue output choice | 4 | Both options occupy one byte, separate bits 0/1; distinct physical number fields +3/+4 relative to Type, actor refs -43/-39. Native scheme initialization 0x3718a–0x371b7 and 0x3945a–0x39477 sets the option together with its physical number and actor configuration. Physical output selection, not a relay manual command. |
| Shared demand/pump/valve activity | 6 | Actual native registry add/remove for group 4 types 1–3, independently asserted in §4.42. These values install/remove the native function record, distinct from existing manual modes. The detailed type-specific deletion callback effects remain unproven; they are not required to authorize an installed-program mapping write, which is outside DS-PAR-03. |
| Heat exchanger circulation activity | 1 | Exact native menu mask Never; no supported operator menu entry. Existing visible circulation operating settings retained. |
| Total | 70 | Exact diagnostic reasons for all, no new arbitrary writes. |

All 70 remain covered by Discovery metadata/readout subject to actual installed applicability. Existing 2154 typed operational bindings are preserved; no new writable parameters were introduced in this final classification. The archive test now requires the full native menu inventory to have zero unresolved semantic review entries. This completes the source menu classification, not physical acceptance or HA qualification. All exact source checks and existing real HA candidate qualification, followed by authorized 1.2.17 release gates, remain mandatory. The supplied separate DLL is not locally mounted; exact registered archive analysis was performed in the existing CI. No reset, assignment replay, physical operation, new workflow or vendor redistribution.

### 4.45. RPT transport correction and BX Plus candidate regression

Reopened the owner-supplied RPT 2.02 Java code: AbstractVBusConnection.setValueById encodes 0x0200/0x0400 + seven-bit subindex; listener $3 correlates 0x0100 + subindex and value ID. bvtSetBulkValueById encodes 0x1500 + subindex with lower 16-bit ID; TransferSerial.setBulkValueById and startBulkTransactionMode accept nonnegative status, while stopBulkTransactionMode logs commit result. We retain explicit rejection of negative commit status and exact pre/post readback instead of treating a commit reply as persistence proof. The transport now handles caller-authorized arbitrary word counts within the native seven-bit subindex and multiple parameter IDs in one ordered bulk operation, with no second writer; weekly codec remains exactly three words. Negative-stage tests use signed negative refusal, positive acknowledgements tested independently, no replay after partial failure. No new public arbitrary-write API. JobParam and native commissioning sequences remain separately unimplemented.

Candidate qualification run 46165767712 baseline passed but upgrade failed at the solid-fuel differential check because COMPOUND_NAMES[0] had changed to the room differential (raw 10, displayed 2 °R), while assertions still expected solid-fuel raw 50 / 10 °R at ID 6914. Use explicit solid-fuel semantic ID; preserve the original write/readback and add room differential unit-switch checks. This is a test defect diagnosis, not yet proof that full upgrade passes. Other controllers, SET replacement and physical commissioning are not qualified.

### 4.46. Reusable profile binding and qualification pacing

Move the BX Plus weekly owner list, weekly contract factory and menu review callback into the existing ControllerProfile. Generic runtime and diagnostics consume the selected profile instead of independently checking BX addresses/changesets for those decisions. Existing BX Plus contracts and unique IDs are unchanged. Binding review reports concrete rejected variant reasons while preserving unrelated compatible controls. This is a narrow reuse improvement, not a second controller implementation. The weekly codec and other native BX-specific layouts remain in their established implementation. The isolated HA semantic matrix accelerates only idle reconnect/discovery gaps after the production-paced lifecycle, contention, release and failure cases; production pacing restored before uncertain bulk-write recovery and shutdown/restart. No product pacing changed or test action removed.

### 4.47. Qualification fixture audit (before rerun)

Exact HA run 46168357163 passed the predecessor baseline, fixed differential and circulation journeys, then the independent TCP peer raised KeyError 3420 during the solar pause-speed save. All literal peer register references were inventoried against actual fixture declarations and setup. Three persistent flags (3420, 3422, 3424) were incorrectly read from the volatile/selector dictionary; native contract confirms each is a persisted switch. Fix all three, not only the observed failure. The previous soak isolation remains intact. Audit also found initial Celsius values whose linear Fahrenheit representation is off the native 2°F grid; choose equivalent-grid independent test values for solar target, summer night, cooling threshold and DHW pair, preserving all intended positive writes. Remove unrelated fallback solid-fuel conditions for other thermal families; keep actual solid-fuel predicates for its own IDs. Add a fast AST-based preflight in existing developer suite importing the real independent peer declarations and setup without HA, checks all literal register references, disjoint storage and alias maps, and checks all compound temperature/difference wire encodings against actual profile contracts in both units. No production code changes. The long HA gate remains mandatory. Earlier 480-second phase limit was approached before even the first 27 saves of the expanded matrix could finish. Give upgrade alone a 1,800-second budget and the entire existing job 50 minutes; baseline/restart/rollback retain 480 seconds. This is a qualification budget, not a production timing change or relaxed functional assertion. The initial audit source run 46169469234 passed both new developer tests but Ruff correctly rejected exec; use a standard module import with HA imports scoped to qualify() instead.


**Bounded grant handoff and passive opportunity (6 December, 1.3.4 TEST):** Apply the bounded-turn principle of BACnet MS/TP (RFC 8163) and age-based polling used by eBUS (ebusd message polling priority) to the existing serialized VBus owner, not their wire protocols. One waiting capture batch receives a turn after admitted control/measurement work; a new necessary recovery or foreground command retains priority, and stop/unload cancels admission. Optional inventory rotation yields to that same P3 capture demand and resumes from its retained cursor. No second scheduler, queue, transport owner or persisted state. Ordinary reads re-evaluate the legal gap at each grant; after a successful grant consuming at least the existing five-second nominal polling interval, leave a bounded five-second passive opportunity before more routine reads, independent of HTTP cadence or renewal. Actual measured grant service and applied spacing feed the existing operating timing estimator. The verified transport minimum, failure backoff, explicit load limit, foreground action and release guards remain authoritative. The long-grant quiet margin is a conservative engineering choice to validate, not a physical optimum. Reuse the strict actual capture-grant test hook after transport recovery, for foreground contention and for the held active-shutdown checkpoint. Relative performance versus 1.3.3 is diagnostic; actual renewal, native lifecycle and exact artifact checks remain mandatory.

References: [RFC 8163, MS/TP bounded token use](https://www.rfc-editor.org/rfc/rfc8163); [ebusd message definitions, polling priority](https://github.com/john30/ebusd/wiki/4.1.-Message-definition). These are engineering analogies, not RESOL timing specifications.
