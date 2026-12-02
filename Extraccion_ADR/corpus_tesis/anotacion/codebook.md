# Codebook for ADR elements with evidence (v1.2, draft 2026-11-20)

Format after Halterman and Keith (2026, *Codebook LLMs*): for each category, a
definition, the unit, what is included, what is excluded (and where it goes
instead), whether nesting is allowed, and positive and negative examples.

This single text is given unchanged to the three annotators: the human
annotator (gold review), Gemini (`Anotador_LLM/anotar_gemini.py`) and Qwen
(`Prototipo/pipeline.py`). It is written in English because the ADRs, and
everything Qwen reads, are in English. It consolidates guide §0 and the agreed
criteria (a)-(u) of `criterios_anotacion.md` for the categories below; where
they disagree, this codebook prevails.

Examples come only from development ADRs that are **not** in the annotated
subset, so no gold answer of development or test is shown to the models:
`0028-content-security-policy-hardening.md` (CSP),
`0018-supported-databases.md` (DB), `0002-do-not-clone-request.md` (CLONE),
all in the development partition.

## General rules

- **G1 Verbatim evidence.** Every evidence is a verbatim fragment of the ADR.
- **G2 One unit per entry.** Each category below says what one entry is. A list
  item is one entry; never join several list items in one evidence.
- **G3 No double labelling.** A fragment belongs to one category only. The only
  nesting allowed is the one stated in a category ("Nesting"). In particular,
  the evidence of the decision does not include the reasons, effects or details
  that follow it: those are separate entries.
- **G4 Content over heading, with two exceptions.** Classify by what the
  fragment says, not by the section it is in, except that every item under a
  Consequences heading (including Risks, Implications, Outcomes) is a
  consequence, and every item under a Decision Drivers heading is a driver.
- **G5 Absent means absent.** If the ADR does not state an element, there is no
  entry. Only the decision is mandatory.
- **G6 Lead-ins are not annotated.** A sentence that only announces a list
  ("The report recommendations require:", "Limit DB support to the following:")
  is not an entry; the list items are.

## context

- **Definition.** The current situation or background that motivates the
  decision: what exists, what happened, what is known.
- **Unit.** One entry: the first paragraph of the Context (or Context and
  Problem Statement) section. Later paragraphs and subsections are not annotated.
- **Include.** Descriptions of the current state, prior decisions cited as
  background, findings that triggered the ADR.
- **Exclude.** Criteria listed under a drivers heading (-> driver); options
  (-> alternative).
- **Nesting.** The problem may lie inside the context paragraph; annotate both.
- **Positive.** CSP: "An ITHC finding (5.1.3: Content-Security Policy
  Misconfigurations) identified that the application CSP allowed `unsafe-inline`
  … increasing the impact of script injection and data exfiltration."
- **Negative.** If the section contains only the problem sentence (a single
  question), there is no context entry, only a problem entry.

## problem

- **Definition.** What the decision must resolve, stated explicitly: a question
  ("Which …?", "How might we …?") or an explicit statement that something in the
  current situation is a difficulty or will not work.
- **Unit.** One entry per stated question or difficulty.
- **Include.** Questions; sentences that name a shortcoming as the reason a
  decision is needed ("The two-layer structure adds complexity").
- **Exclude.** Neutral background with no difficulty stated (-> context);
  criteria under a drivers heading (-> driver); reasons for the chosen option
  (-> justification).
- **Statements of need.** A sentence that only states a need or
  goal ("We need a way to …", "We want to …") is context, not problem, unless it
  is phrased as a question or names a difficulty.
- **Nesting.** May lie inside the context entry.
- **Positive.** DB: "This claim is not correct, SQLAlchemy will behave
  differently on different databases, and features relied on by the recorder may
  work differently, or not at all, in different databases."
- **Negative.** CLONE: "To allow multiple loaders / actions to read the body of
  a request, we have been cloning the request before forwarding it to user-code."
  (background, no difficulty yet -> context). A sentence such as "We need a way
  to collect logs from our services." (need, not a question or a difficulty
  -> context).

## decision

- **Definition.** The main choice adopted by the ADR. Exactly one per ADR, even
  if it adopts several things at once (criterion a).
- **Unit.** The sentence that states the choice ("Chosen option: …", "We will …",
  "Decision: …"); if there is none, the first sentence of the decision section.
  One sentence, never a paragraph.
- **Exclude.** Reasons (-> justification), effects (-> consequence), and
  details of how the choice is carried out (-> additional_information).
- **Nesting.** A reason written in the same sentence ("Chosen option: X,
  because …") is also annotated as justification inside the decision sentence
  (criterion e). Nothing else may be nested in the decision.
- **Positive.** DB: "Support a limited set of databases, and also limit the
  supported versions for the supported databases in a similar way as we have
  limited installation types for Home Assistant."
- **Negative.** DB: the decision evidence does not continue with "This greatly
  reduces the maintenance effort, …" (-> justification) nor with the list of
  versions (-> additional_information).

## justification

- **Definition.** Why the option was chosen, including evidence gathered before
  choosing ("We have tested …") and reasoning against the other options inside
  the decision section (criteria c, d, j, k).
- **Unit.** One entry per reason (per sentence, or per list item).
- **Exclude.** What changes or costs because of the choice (-> consequence);
  pros and cons attached to a specific option in the options section
  (-> argument).
- **Nesting.** May lie inside the decision sentence (see decision).
- **Positive.** DB: "This greatly reduces the maintenance effort, making it
  easier to implement and test new features and giving the end-user a better
  experience with reliable upgrades." CLONE: "These request methods are not
  allowed to have a body, therefore you should not be reading it in your Remix
  loader function."
- **Negative.** CSP: "Operations gain a reversible runtime switch for controlled
  rollout and recovery." (under Consequences -> consequence).

## additional_information

- **Definition.** Everything the ADR adds about the adopted decision that is not
  the decision sentence, a reason or an effect: sub-decisions and details of how
  it is carried out (scope, parameters, rollout steps, policies), clarifying
  examples, conditions to revisit it, notes on how options were considered,
  references, links and ADRs outside the corpus (criteria b, f, i, p, r, s).
- **Unit.** One entry per sentence or list item; a block of link references is
  one entry.
- **Exclude.** The main decision sentence (-> decision); reasons
  (-> justification); effects, and anything under a Consequences heading
  (-> consequence).
- **Nesting.** None.
- **Positive.** CSP: "To support safe rollout and operational response, we
  retain `CSP_REPORT_ONLY` as an environment toggle:" is a lead-in, but
  "Report-only in production is temporary and only for rollout diagnostics or
  break-glass incident mitigation." is an entry. DB: "MariaDB ≥ 10.3 (2017)";
  "Start to emit warnings about unsupported databases in Home Assistant 2021.11,
  the recorder will fail to start with Home Assistant 2022.2."; "In case a
  minimal version bump is required, this will be announced as a breaking change,
  with a depreciation period of 2 release cycles (2 months)."
- **Negative.** CLONE: "Loaders always receive a null body for the request."
  (under Consequences -> consequence).

## consequence

- **Definition.** What changes, improves or costs because the decision was made,
  including risks. Polarity: positive, negative (includes risks) or neutral
  (criterion o).
- **Unit.** One entry per list item or paragraph, with its first sentence as
  evidence. Subsections inside Consequences are consequences.
- **Exclude.** Reasons for choosing (-> justification), even when they mention a
  benefit.
- **Nesting.** None.
- **Positive.** CSP, four entries, one per bullet: "Security posture improves
  against inline/script injection abuse paths." (positive); "Some frontend
  refactoring is required to remove inline styles/scripts that conflict with
  stricter policy." (negative); …
- **Negative.** CSP: one evidence containing two or more bullets.

## argument

- **Definition.** A pro or con of one specific option, stated next to that
  option (Pros and Cons of the Options, Good/Bad, advantages described with the
  option) (criteria d, n).
- **Unit.** One entry per pro or con, linked to its option.
- **Exclude.** Reasoning in the decision section (-> justification); a list of
  options without pros or cons has no arguments.
- **Nesting.** None.
- **Example (schematic).** "* Good, because it is maintained" and "* Bad,
  because it is slow" under option B are two entries for B.

## decision_driver

- **Definition.** A criterion or force listed under a Decision Drivers heading
  (or Drivers, Decision Criteria, Forces). Not inferred from other sections.
- **Unit.** One entry per list item (its first sentence if long).
- **Positive.** CSP: "Reduce XSS and exfiltration blast radius".
- **Negative.** A reason in the context with no drivers heading (-> no entry).

## participant

- **Definition.** A person or team that decides, is consulted or is informed
  (Deciders, Consulted, Informed). Contributors are not participants (t).
- **Unit.** One entry per person or team, with the name as evidence.
- **Example (schematic).** "Deciders: @ana, @luis" gives two entries, "@ana"
  and "@luis", never one entry with the whole line.

## confirmation

- **Definition.** A mechanism to verify continuously that the decision is
  complied with (Confirmation section). It almost never exists. Evidence
  gathered before choosing is justification (k); a test policy is
  additional_information (s).
