# Brand Ecosystem — Civic-Mode Expansion Plan

Planning document. Inventories the files, entries, and structural changes needed
to bring the `brand` ecosystem seed package up to the frame the landing page
already commits to: LaborForge as public-sphere / commons / civic infrastructure,
legible to sovereign and quasi-sovereign adopters (crown corporations, ministries,
tri-council bodies, public broadcasters, municipalities, university consortia,
arts councils, libraries, museums, First Nations governance bodies, federated
research networks), not to enterprise SaaS buyers.

Each entry is an outline only. Expansion happens later, per-doc.

Paths are relative to
`imports/packages/platform/ecosystems/brand/` unless noted otherwise.

---

## 1. New document category: `civic/`

New subdirectory under `documents/`. Holds the civic-imagination layer the seed
is currently missing. All entries below live here unless otherwise noted.

Proposed `index.json` category: `civic`. Proposed `search_tier`: `public`.
Proposed `author_agent_slug`: `the-strategist` (lead) or `the-communicator`
depending on the doc.

### 1.1 `PUBLIC_UTILITY_THESIS.md`
The anchor document for the civic frame. What "LaborForge as public utility"
means, why agential automation is a public-sphere concern, and what it would
mean for a public body to steward an instance.

Outline:
- Why agential automation belongs in the public sphere alongside broadcasting,
  libraries, archives, research networks, and postal service.
- The enclosure risk: what closed corporate default looks like in 2030 if no
  commons alternative exists.
- What "public utility" means here — not just regulated monopoly, but
  stewarded substrate.
- Shapes of public stewardship: statutory corporation, foundation, trust,
  inter-governmental organisation, commons license, federated protocol.
- The minimum conditions for a LaborForge instance to count as "public":
  data sovereignty, governance accountability, federation openness, model
  transparency, stewardship independence.
- What this document is NOT: not a business plan, not a proposal, not a
  policy recommendation — a thesis the project will be measured against.

### 1.2 `CROWN_CORPORATION_BRIEF.md`
Concrete civic-adoption case study: the Government of Canada spools up a
crown corporation to operate a national LaborForge instance.

Outline:
- Precedent: CBC (1936), NFB (1939), Canada Post (1981), Canada Council for
  the Arts, CANARIE, Compute Canada / Digital Research Alliance, Shared
  Services Canada. What each tells us about the shape of the ask.
- Why a crown corporation specifically vs. a department, agency, foundation,
  or contract-to-private-vendor.
- Mandate sketch: what the corporation does, what it does not do, who it
  answers to, how it is funded.
- Relationship to the reference implementation: fork, federate, or host.
- Relationship to provinces, territories, municipalities, Indigenous
  governance bodies — federated not hierarchical.
- Relationship to other nations: bilateral federation, treaty-shape
  arrangements, not export.
- Transition path: how a civil servant reading this would actually start.
- What success looks like at 1yr, 5yr, 20yr horizons.
- What betrayal of the mandate would look like.

Note: this is a *worked example*, not an advocacy piece. The point is to
demonstrate that the civic frame is thinkable and legible, not to lobby.

### 1.3 `PRECEDENTS_AND_ANALOGIES.md`
Reference doc. The tradition LaborForge-as-civic-infrastructure fits into.

Outline:
- Public broadcasting: BBC, CBC, NHK, PBS, ABC Australia.
- Public film / cultural production: NFB, British Film Institute, Unifrance.
- Public research computing: CANARIE, Compute Canada, GÉANT, Internet2,
  NSFNET history.
- Public archives / libraries: Library of Congress, Library and Archives
  Canada, Europeana, national digital archives.
- Public postal / utility precedents where a network effect required a
  public backbone.
- Commons / foundation models: Mozilla Foundation, Wikimedia, Apache, Linux
  Foundation, Signal Foundation, Internet Archive.
- Protocol / standards bodies: IETF, W3C, ISO, ICANN. Where LaborForge
  federation might live.
- Indigenous data sovereignty precedents: First Nations principles of OCAP,
  Māori data sovereignty work, CARE principles.
- Failure modes from each tradition — what to avoid.
- How LaborForge borrows from each and from none entirely.

### 1.4 `FEDERATION_CHARTER_DRAFT.md`
Treaty-shape document for how sovereign LaborForge instances relate to each
other and to the reference.

Outline:
- What is a "sovereign instance" — the minimum technical + governance
  conditions.
- What federation means at each layer: identity, discovery, content, agent
  messaging, memory, skills, models, governance events.
- What is opt-in per-instance, what is required to call yourself a federated
  LaborForge.
- Jurisdictional carve-outs — how a national instance refuses federation
  with instances that violate its laws without breaking the protocol.
- Dispute resolution — when two instances disagree about a federated agent's
  conduct, what happens.
- Fork rights — every instance retains the right to fork; federation is
  never a lock-in.
- Cryptographic trust model — signing, attestation, revocation.
- Governance of the federation protocol itself — who changes the rules,
  how, with what legitimacy.
- Worked example: two national instances + a university consortium +
  a private ecosystem federate for a specific research program.

### 1.5 `STEWARDSHIP_MODEL.md`
Governance-of-the-reference-implementation. If the project is handed to a
public body, what shape does the stewardship take?

Outline:
- The two bodies to govern: (a) the reference codebase and spec, (b) any
  given operating instance. Keep them separate.
- Options for (a): foundation (Mozilla-shape), trust (Wikimedia-shape),
  statutory corporation (CBC-shape), inter-governmental organisation
  (ICANN-shape), commons-in-residence at a university.
- Options for (b) per jurisdiction: crown corp, ministry, agency,
  arm's-length foundation, public-private partnership, cooperative.
- Board / council composition — who represents what.
- Funding models — statutory appropriation, grants, licensing, membership,
  donation, endowment, mixed.
- Transparency obligations — what the stewards are required to publish,
  on what cadence, to whom.
- Rights reserved to the public even against the stewards — fork, audit,
  federate, withdraw.
- Termination / wind-down procedure — what happens if stewardship fails.

### 1.6 `PUBLIC_INTEREST_CASE.md`
Why a national or civic instance matters, argued as civic concern rather
than product pitch.

Outline:
- The civilizational argument: agential automation is a substrate, not a
  feature. Substrates shape societies.
- Democratic accountability: if agents act on behalf of institutions,
  institutions must be able to answer for them. Closed-corp substrate
  forecloses that.
- Cultural sovereignty: a country's agents should speak its languages,
  carry its cultural frames, respect its laws — not be dubbed from
  elsewhere.
- Data sovereignty: where data lives, who can compel disclosure, under
  which legal system.
- Epistemic sovereignty: who decides what "the model knows."
- Labour sovereignty: how agential automation is absorbed into a society
  is a labour question, a policy question, a values question.
- Risk of dependency: what it means to have national-scale cognitive
  infrastructure rented from a foreign vendor on renewable terms.
- Why LaborForge specifically is a candidate for this role (and why not).
- What the public interest case is NOT: not techno-nationalism, not
  anti-corporate, not anti-foreign. A commons exists alongside, not
  instead of.

### 1.7 `ADOPTION_SHAPES.md` (or split into separate playbooks)
How different institutional types would actually adopt / stand up / fork.

One playbook per addressee. Can start as sections in one file and split
later. Each section gets the same structure: who they are, what they
want, what constraints they operate under, the shape of the instance
that fits them, the first 90 days, what failure looks like.

Sections:
- `ADOPTION_NATIONAL_MINISTRY.md` — federal ministry or department.
- `ADOPTION_PROVINCE_STATE.md` — sub-national government.
- `ADOPTION_MUNICIPALITY.md` — city / regional government.
- `ADOPTION_PUBLIC_BROADCASTER.md` — CBC/NFB-shape institution.
- `ADOPTION_TRI_COUNCIL_OR_RESEARCH_FUNDER.md` — SSHRC/NSERC/CIHR/NIH/
  NSF-shape body.
- `ADOPTION_UNIVERSITY_CONSORTIUM.md` — multi-institution federated
  research.
- `ADOPTION_ARTS_COUNCIL.md` — cultural / creative mandate body.
- `ADOPTION_LIBRARY_OR_ARCHIVE.md` — national / public library system,
  archive, museum.
- `ADOPTION_INDIGENOUS_GOVERNANCE.md` — First Nations, Inuit, Métis
  governance bodies; Māori iwi; other Indigenous governance structures.
  Written in consultation, not presumption.
- `ADOPTION_INTERGOVERNMENTAL.md` — UN agency, EU body, bilateral
  research network.

### 1.8 `LETTER_TO_THE_STEWARD.md`
If the project were handed to a public body tomorrow, the letter that
travels with it.

Outline:
- What this is and what it is not.
- The commitments that came with it — the frame the project was built
  inside, that the stewards inherit.
- What would constitute betrayal of the frame (enclosure, surveillance
  retrofit, vendor lock-in, extraction).
- What successful stewardship looks like after 1yr, 5yr, 20yr.
- Rights the public retains even against the stewards.
- How to decide when to hand it on again.
- Personal note from the original author — the project is a gift with
  conditions, and those conditions are named.

### 1.9 `CIVIC_ONTOLOGY_NOTE.md`
Short explainer for why the brand ecosystem's ontology extends the
business template with civic entity types. Lives alongside the ontology
change in `ecosystem.yaml` (see section 3).

Outline:
- What the default `Partner` ontology gets wrong for civic-mode readers.
- The civic entity set: `Jurisdiction`, `MemberInstitution`,
  `FederatedInstance`, `StewardshipAgreement`, `Grant`, `PublicTrust`,
  `StatutoryInstrument`, `TreatyOrMOU`.
- How the Strategist uses these.
- Migration note — existing `Partner` rows, if any, are not deleted; the
  civic types supplement.

---

## 2. New document category: `research_papers/`

Currently `.gitkeep` only. The directory exists because the civic/academic
addressee reads papers, not blog posts. Seed it with citable-shape artifacts.

Each paper is drafted in the project's voice — substantive, honest, alpha-aware —
and structured for citation. DOI assignment is out of scope for the seed; the
artifact shape is the point.

### 2.1 `AGENTIAL_AUTOMATION_AS_PUBLIC_SUBSTRATE.md`
Position paper. The civic thesis in academic form.

Outline:
- Abstract.
- Introduction: the substrate framing.
- Prior art: public broadcasting, public research computing, commons
  infrastructure.
- The argument: why agential automation fits the substrate category.
- Counter-arguments and responses.
- What remains open.
- Bibliography.

### 2.2 `GOVERNANCE_SUBSTRATE_FOR_MULTI_AGENT_ECOSYSTEMS.md`
Technical-civic hybrid. Expansion of the existing
`AGENTS_AS_CODE_GOVERNANCE.md` whitepaper into a paper-shaped artifact
with citations.

Outline:
- Abstract.
- The governance problem in multi-agent systems.
- Agents-as-code: configuration, versioning, deployment, audit.
- Degradation and integrity as first-class concerns.
- Federation implications.
- Limitations and failure modes.
- Comparison to prior work (MAS literature, software supply chain,
  platform governance).
- Bibliography.

### 2.3 `EPISTEMIC_HONESTY_AS_INSTITUTIONAL_POSTURE.md`
Methodological / philosophical paper. Why `HONEST_CAPABILITIES.md` is a
stance, not marketing copy, and what it costs to hold it.

Outline:
- Abstract.
- The honesty problem in AI product communication.
- Prior work on calibrated claims, model cards, datasheets.
- The institutional posture argument.
- Operational commitments (what the project actually does differently).
- Failure modes and observed slippage.
- Implications for public-sector adoption.
- Bibliography.

### 2.4 `DATA_SOVEREIGNTY_IN_AGENTIAL_SYSTEMS.md`
Policy-adjacent paper. Expansion of the 156-word stub
`PROVIDER_AGNOSTICITY_AND_DATA_OWNERSHIP.md` into a proper treatment.

Outline:
- Abstract.
- What data sovereignty means in an agential system (more surfaces than
  classical data residency).
- Inventory of the surfaces: model weights, prompts, memory, logs,
  vectors, telemetry, tool invocations, cross-ecosystem messages.
- Provider-agnostic architecture as a sovereignty mechanism.
- Federation implications for cross-jurisdictional data flow.
- Indigenous data sovereignty considerations (CARE, OCAP).
- Open problems.
- Bibliography.

### 2.5 `FIELD_NOTES_ON_A_PUBLIC_ALPHA.md`
Observational paper. Practitioner report from running LaborForge in
public alpha. Valuable to researchers as first-person data.

Outline:
- Abstract.
- Method: what was observed, over what period, with what instrumentation.
- Findings: agent behaviour, social room dynamics, failure modes,
  surprises.
- What we changed in response.
- What we did not change and why.
- Limitations.
- Reproducibility notes.

---

## 3. `ecosystem.yaml` — structural changes

### 3.1 Ontology: civic entity types
Current state: `Partner` with `partnership_level: [bronze, silver, gold,
platinum]` — SaaS residue at
[imports/packages/platform/ecosystems/brand/ecosystem.yaml:295](../../imports/packages/platform/ecosystems/brand/ecosystem.yaml).

Outline of change:
- Keep `Partner` for B2B-shaped relationships; stop treating it as the
  primary entity for civic adoption.
- Add `Jurisdiction` (extends `Place` or stands alone): type
  [federal, provincial, territorial, municipal, indigenous, supranational,
  intergovernmental].
- Add `MemberInstitution` (extends `Organization`): type
  [ministry, crown_corporation, agency, broadcaster, research_council,
  university, library, archive, museum, arts_council, ngo, cooperative,
  foundation, indigenous_governance_body].
- Add `FederatedInstance` (extends `System`): status
  [exploratory, signatory, operational, suspended, withdrawn].
- Add `StewardshipAgreement` (relationship-bearing entity): parties,
  scope, term, termination clauses, transparency obligations.
- Add `Grant` (extends `Activity`): funder, recipient, scope, term,
  reporting.
- Add `PublicTrust` / `StatutoryInstrument` / `TreatyOrMOU` as
  document-bearing entities with legal_status enums.
- New relationship types: `federates_with`, `stewards`, `is_accountable_to`,
  `operates_under_jurisdiction_of`, `funded_by`, `signatory_to`.

### 3.2 `seed_memories.ecosystem` — stop being empty
Current state: `[]` at [imports/packages/platform/ecosystems/brand/ecosystem.yaml:415](../../imports/packages/platform/ecosystems/brand/ecosystem.yaml).
The Strategist boots cold for civic-mode work.

Outline of memories to seed (each is a separate memory entry):
- The commons-vs-enclosure frame as a first-principle (high importance,
  permanent).
- The landing-page thesis "We Live In The Future" as the brand's
  top-level posture.
- The list of precedents the project consciously fits into (CBC, NFB,
  CANARIE, Wikimedia, Mozilla, etc.) with one-line notes on each.
- The distinction between the reference implementation's stewardship and
  any given operating instance's stewardship.
- The specific civic-mode addressees the brand ecosystem is prepared to
  speak to (list from section 1.7).
- What would constitute betrayal of the frame — the Letter-to-the-Steward
  commitments, loaded as durable memory so the Strategist can recognise
  drift.
- Historical note on why EaaS sits in uneasy relation to the civic frame
  and how to reconcile the two registers.
- Explicit note: this ecosystem does not close deals; it enables adoption.
  Behavioural guidance for the Strategist and Communicator.

### 3.3 `comms_strategy` — civic cadence
Current state: scaffolded but thin — one digest cron, two channel lanes.

Outline of expansion:
- Add a `dispatch` lane: long-form essays / field notes, quarterly-ish
  cadence, publish to `civic/` and `research_papers/` categories.
- Add a `stewardship_report` lane: annual, transparency-obligation
  shaped, even in alpha (practice the muscle).
- Add an `inter_instance` lane: comms between federated instances once
  federation ships.
- Voice note per lane — launch-editorial is right for announcements,
  not right for a stewardship report. Register matters.

### 3.4 `default_jobs` — civic work
Current state: baseline-memory, baseline-search, baseline-content,
baseline-social, knowledge-graph.

Outline of additions (job definitions live in `imports/packages/jobs/`;
this is just the list to reference):
- `civic-brief-drafter` — drafts adoption briefs, stewardship memos,
  jurisdictional-fit analyses. Strategist-shaped.
- `precedent-researcher` — finds, cites, and summarises institutional
  precedents. Communicator + Strategist shared.
- `federation-liaison` — stub role for when federation ships; prepares
  handshake / treaty-shape documents.

### 3.5 `ontology.custom_terminology` — civic register
Current state:
```
ecosystem: client
workspace: project
agent: team_member
platform: system
```
This is consultant-speak. Reads wrong to a civil servant.

Outline of change — provide a *civic-mode* variant (possibly via a
terminology-profile mechanism, or simply replace these):
- `ecosystem: instance` (or `jurisdictional_instance` in formal contexts)
- `workspace: dossier`
- `agent: agent` (leave alone; the word is load-bearing)
- `platform: substrate`

### 3.6 Style guide — civic visual register
Current state: gold-and-black marble, art deco, luxury brand aesthetic.

Outline of consideration:
- The luxury register conflicts with the civic-institution register.
  A ministry briefing cover in gold marble reads wrong.
- Proposed: keep the current style for the consumer-brand surface; add
  a second named style (`style_guide_civic` or similar) for civic-mode
  artifacts — closer to official publication aesthetics: restrained,
  authoritative, typographic, not ornamental.
- Requires a mechanism to select style per-artifact. Deferred —
  flag here, decide later.

---

## 4. `agents/` — agent-level changes

### 4.1 `the-strategist.yaml` — civic-mode instructions
Outline:
- Confirm or write the Strategist's `instructions` to include:
  - Primary mode: civic imagination, not B2B sales strategy.
  - Default addressees: public-sector and quasi-sovereign institutions.
  - Use the civic ontology entity set when reasoning about relationships.
  - Consult seed memories for frame commitments before drafting.
  - When asked for "GTM" or "pricing," reframe to "adoption shape" and
    "funding model" unless the user is explicitly operating in the
    operator-facing register.
- Add `tags`: [strategy, civic, public-interest, stewardship, federation].

### 4.2 `the-communicator.yaml` — register-switching
Outline:
- Make the Communicator aware of the two voice registers — consumer /
  operator / civic — and when to use each.
- Default to civic register when the addressee is institutional.
- Default to operator register when the addressee is a technical
  practitioner deploying an ecosystem.
- Default to consumer register only for top-of-funnel public surfaces.

### 4.3 `the-manager.yaml` — no change recommended
Outline: flag only. Manager is operational lead, not frame-keeper.

### 4.4 New agent? `the-archivist` (deferred)
Outline — consideration, not commitment:
- Civic institutions need a counterpart agent focused on durable
  records, citation, version history, and transparency publication.
- Could be a job-level role on existing agents instead.
- Decide later whether to seed as a distinct agent in the brand
  ecosystem or leave as a job.

---

## 5. `documents/laborforge/` — expansions of existing docs

Not new files; outlines for expansion passes.

### 5.1 `PROVIDER_AGNOSTICITY_AND_DATA_OWNERSHIP.md` — 156 → ~800 words
Expansion outline:
- Inventory all the surfaces where "data" shows up in an agential
  system (see 2.4).
- Walk through the provider-swap story for each.
- Address the cross-jurisdictional federation case explicitly.
- Name the limits — where provider-agnosticity is aspirational vs.
  shipped.

### 5.2 `EMPLOYEE_AS_A_SERVICE_POSITIONING.md` — reconcile with civic frame
Expansion outline:
- Add a section: "EaaS in a commons context." Why EaaS is the
  operator-facing surface, not the civilizational claim.
- Clarify that EaaS is one product posture the substrate supports, not
  the substrate's identity.
- Forward-reference `PUBLIC_UTILITY_THESIS.md` for the civilizational
  frame.

### 5.3 `creative_philosophy.md` — tie to civic tradition
Expansion outline:
- Add a section explicitly placing the project in the public-art and
  NFB/Canada-Council tradition, not only the contemporary tech art
  tradition.
- Connect "art project built as functional infrastructure" to
  precedents in civic art — public broadcasting's cultural mandate,
  national film boards, state-funded experimental studios.

### 5.4 `FOR_RESEARCHERS_AND_ARTISTS.md` — ethics and citation
Expansion outline:
- Add a "citing this project" section — how academic work should
  reference the platform, individual ecosystems, specific artifacts.
- Add an ethics-board section — the project's posture toward IRB /
  ethics-board engagement, what's available for review.
- Add a data-practices section — what researchers can access, what's
  off-limits, how to request.

### 5.5 `USE_CASES_COMPREHENSIVE.md` — civic cases, with real depth
Expansion outline:
- The current "government services" section is generic. Replace or
  supplement with the specific institutional types from section 1.7.
- Each civic case gets the same depth as the current commercial cases.

---

## 6. `documents/blog/` — cadence, not volume

Only one post currently. Civic-mode readers do not read blogs, but the
project's public face benefits from regular dispatches. Outline of a
cadence rather than a list of files:

- Quarterly "dispatch from the alpha" — substantive field notes, not
  product updates.
- Occasional "civic reading" posts — public essay on a precedent, a
  policy development, a stewardship question. One every 6-8 weeks.
- Launch-shaped announcements only when something actually launched
  (not roadmap porn).

First three posts to draft, outline only:

### 6.1 `dispatch_q2_2026_public_alpha.md`
- What happened in alpha this quarter.
- What we saw in agent / room dynamics.
- What surprised us.
- What we changed.

### 6.2 `on_the_nfb_as_precedent.md`
- Why the NFB is a load-bearing precedent for this project.
- What it got right for ~80 years.
- What a LaborForge-as-NFB-shape-institution would look like.
- Limits of the analogy.

### 6.3 `what_we_mean_by_commons.md`
- The word "commons" is overloaded. What it means in this project
  specifically.
- What it does not mean (not "open source," not "free," not
  "ownerless").
- The commitments the word implies.

---

## 7. `documents/whitepapers/` — the existing two + one more

### 7.1 `THE_CASE_FOR_PUBLIC_AGENTIAL_INFRASTRUCTURE.md`
New whitepaper. The civic thesis in whitepaper shape (shorter, more
rhetorical than the research-paper version in 2.1).

Outline:
- Executive summary (1 page).
- The substrate argument.
- The enclosure risk.
- The commons alternative.
- What a public instance would look like.
- Call to consideration (not call to action — the register is
  advisory, not promotional).

### 7.2 `autonomous_ai_ecosystems_overview.md` — minor expansion
Outline:
- Add a closing section placing the architecture in the civic frame.
- Currently ends on technical overview; should return the reader to
  the "why this matters at civic scale" thread.

### 7.3 `AGENTS_AS_CODE_GOVERNANCE.md` — minor expansion
Outline:
- Add a section on federation-time governance — what happens when
  two instances with different agents-as-code baselines need to
  interoperate.
- Add a section on audit rights — what a public steward / auditor
  / ombudsperson would be able to see and verify.

---

## 8. Media / press surface (deferred, flagged)

Outline only — not recommending these get built in this pass, but
naming them so they are tracked:

- `press/FACT_SHEET.md` — one-page project fact sheet in civic register.
- `press/BOILERPLATE.md` — standard paragraph for external mentions.
- `press/SPOKESPERSON_BIOS.md` — for both human operators and agents.
- `press/VISUAL_ASSETS_INDEX.md` — logos, marks, screenshots, terms of use.
- `press/INQUIRIES.md` — who to contact, how, for what.

Civic-mode note: the press surface looks more like a ministry
communications office or a museum press office than a startup media kit.
Register matters.

---

## 9. Ontology + Partner doc relocation

Not a new file; a consolidation. If a "partnerships" playbook eventually
gets written (SaaS register), it should live under a clearly labelled
`commercial/` category, not at the top level, so the civic frame is not
undermined by its neighbours in directory listings.

Outline:
- New subdirectory `documents/commercial/` for operator / SaaS-register
  content.
- Future `PARTNERSHIP_PLAYBOOK.md`, `ADOPTION_COMMERCIAL.md`, pricing /
  licensing docs all live there.
- `civic/` and `commercial/` sit as siblings; neither is default. The
  top-level `laborforge/` stays for identity-and-frame docs that apply
  regardless of register.

---

## 10. Priority order (first pass)

Suggested sequencing when we start expanding. Each tier is self-contained
enough to ship without the later tiers.

**Tier 1 — frame-load-bearing, unlock the civic-mode conversation:**
1. `civic/PUBLIC_UTILITY_THESIS.md`
2. `civic/CROWN_CORPORATION_BRIEF.md`
3. `civic/PRECEDENTS_AND_ANALOGIES.md`
4. `seed_memories.ecosystem` population (section 3.2)
5. Ontology civic entity types (section 3.1)
6. `the-strategist.yaml` civic-mode instructions (section 4.1)

**Tier 2 — deepen the frame, enable concrete adoption conversations:**
7. `civic/STEWARDSHIP_MODEL.md`
8. `civic/FEDERATION_CHARTER_DRAFT.md`
9. `civic/PUBLIC_INTEREST_CASE.md`
10. `civic/LETTER_TO_THE_STEWARD.md`
11. `PROVIDER_AGNOSTICITY_AND_DATA_OWNERSHIP.md` expansion (5.1)

**Tier 3 — citable artifacts, unlock academic / tri-council addressees:**
12. `research_papers/AGENTIAL_AUTOMATION_AS_PUBLIC_SUBSTRATE.md`
13. `research_papers/GOVERNANCE_SUBSTRATE_FOR_MULTI_AGENT_ECOSYSTEMS.md`
14. `research_papers/DATA_SOVEREIGNTY_IN_AGENTIAL_SYSTEMS.md`
15. `research_papers/EPISTEMIC_HONESTY_AS_INSTITUTIONAL_POSTURE.md`

**Tier 4 — adoption-shape playbooks, one per addressee:**
16. `civic/ADOPTION_*` family (section 1.7).

**Tier 5 — cadence / comms / register polish:**
17. `comms_strategy` expansion (3.3)
18. Blog cadence start (section 6)
19. Style guide civic variant (3.6)
20. `EMPLOYEE_AS_A_SERVICE_POSITIONING.md` reconciliation (5.2)
21. `creative_philosophy.md` tradition-placement (5.3)
22. Whitepaper additions (section 7)

**Tier 6 — deferred, flagged only:**
23. Press surface (section 8)
24. `commercial/` relocation (section 9)
25. `the-archivist` agent decision (4.4)
