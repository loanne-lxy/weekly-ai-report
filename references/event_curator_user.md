Return ONLY a JSON array, one object per sub-event. Every input article index must occur
exactly once in article_indices within its input event_index, including rejected articles.
Input indices are LOCAL to each event. Evidence indices use that same input numbering.
Required fields for a relevant event:
event_index, article_indices, is_relevant, grouping_type, event_title,
breakthrough, problem, research_value, short_summary, limitations, category,
importance, importance_rationale, novelty, novelty_rationale, impact, impact_rationale,
evidence: [{"index": 0, "relevance": 0.95, "reason": "why this supports the event", "quote": "verbatim source excerpt"}].
For rejected events only event_index, article_indices, is_relevant=false, relevance_reason are required.
Category must be one of LLM, Agent, AI for Science, 设计仿真, 数字孪生.
Do not return markdown or any explanation outside the JSON array.

For news_event set same_concrete_event=true. For research_theme set same_research_problem=true and research_question to the bounded shared problem; evidence reasons must distinguish individual contributions.

Use only articles assigned to this sub-event for the following optional fields. Do not
change importance, novelty or impact because of these fields. Omit unsupported fields.

- `event_occurrence`: `{"basis":"explicit_date","date":"YYYY-MM-DD","index":0,"quote":"verbatim sentence confirming this event and its date"}`.
  Provide this field only for a news_event.
  Use the date the underlying change happened, not the publication date of a review or
  a recap. The excerpt must include the full date, including its year, and connect it
  to the specific change. For a contemporaneous first-person announcement by the
  organization making the change, use `{"basis":"announcement","index":0,"quote":"verbatim first-person announcement including the release action"}`.
  Use this fallback only when the article has a publication date and is announcing
  the change now, rather than previewing a future release or recalling an earlier one.
  If the week contains a genuinely new evaluation or follow-up, date the change the
  event actually describes. Do not use a later article date to refresh an old release.
- `reader_significance`: `{"level":"material","index":0,"quote":"verbatim evidence for the change or result","reason":"short Chinese explanation of who can now do or decide what differently"}`.
  Supply it for each retained group whose consequence can be assessed from the sources,
  including limited consequences. Assess news and research in all domains on one scale:
  - `limited`: a routine update, a single narrow pilot, or an incremental result with limited consequences.
  - `useful`: a concrete option or finding that informs a defined use case or evaluation.
  - `material`: a substantial change to a central workflow in a field, a generally
    usable new resource, or a demonstrated result that changes a consequential decision.
  - `major`: a confirmed change with broad consequences across workflows or for the
    users of a shared dependency. Examples include a named new generation of a general
    flagship model, a material change to an established platform or standard, or
    compelling evidence that overturns a broadly relied-on research practice.
  Judge the actual change and the applicable audience. A short direct announcement
  can establish a named release and its positioning without establishing availability,
  technical gains, adoption or measured attention. Label announced releases accurately.
  A publisher's reputation, promotional superlatives, article count, planned releases
  and benchmark numbers alone do not establish scope. A research theme's evidence must
  show the shared consequence, not attribute one member's outcome to every member.
