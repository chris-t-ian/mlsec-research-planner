import { Tabs, TabsList, TabsTrigger, TabsContent } from "@/components/ui/tabs"
import { Badge } from "@/components/ui/badge"

// Research workspace panel. Data only: every string comes from props and is rendered as a
// React text child. Nothing here is clickable, no state is kept (every update remounts the
// element, so the selected tab comes from props). Styling: rp- classes in public/custom.css.

const TAB_LABELS = { plan: "Plan", verdict: "Verdict", experiment: "Experiment" }

function Section({ title, children }) {
  return (
    <div className="rp-section">
      <div className="rp-heading">{title}</div>
      {children}
    </div>
  )
}

function Lines({ items }) {
  return (
    <ul className="rp-list">
      {(items || []).map((t, i) => (
        <li key={i}>{t}</li>
      ))}
    </ul>
  )
}

function Chips({ items }) {
  return (
    <div className="rp-chips">
      {(items || []).map((t, i) => (
        <Badge key={i} variant="secondary">
          {t}
        </Badge>
      ))}
    </div>
  )
}

function Findings({ items }) {
  if (!items || items.length === 0) return null
  return (
    <ul className="rp-list">
      {items.map((f, i) => (
        <li key={i}>
          <span className="rp-tag">{f.severity}</span> ({f.check}) {f.message}
        </li>
      ))}
    </ul>
  )
}

function PlanTab({ plan }) {
  return (
    <div>
      <Section title="Your idea">
        <p className="rp-text">{plan.idea}</p>
      </Section>
      {plan.restated ? (
        <Section title="How I understood it">
          <p className="rp-text">{plan.restated}</p>
        </Section>
      ) : null}
      {plan.topic ? (
        <Section title="Topic">
          <Badge variant="outline">{plan.topic}</Badge>
        </Section>
      ) : null}
      {plan.key_terms && plan.key_terms.length > 0 ? (
        <Section title="Key terms">
          <Chips items={plan.key_terms} />
        </Section>
      ) : null}
      {plan.questions && plan.questions.length > 0 ? (
        <Section title="Sub-questions">
          {plan.questions.map((q, i) => (
            <div key={i} className="rp-card">
              <div className="rp-strong">
                {q.label}: {q.question}
              </div>
              <Lines items={q.queries} />
              <div className="rp-muted">Why: {q.why}</div>
            </div>
          ))}
        </Section>
      ) : null}
      {plan.assumptions && plan.assumptions.length > 0 ? (
        <Section title="Assumptions">
          <Lines items={plan.assumptions} />
        </Section>
      ) : null}
      {plan.avoided && plan.avoided.length > 0 ? (
        <Section title="Papers avoided from the previous attempt">
          <Lines items={plan.avoided} />
        </Section>
      ) : null}
      {plan.refine_note ? <p className="rp-muted">{plan.refine_note}</p> : null}
    </div>
  )
}

function VerdictTab({ verdict }) {
  return (
    <div>
      <div className="rp-verdict">{verdict.head}</div>
      {verdict.confidence ? <div className="rp-muted">Confidence: {verdict.confidence}</div> : null}
      {verdict.help ? <p className="rp-text">{verdict.help}</p> : null}
      <Section title="Closest work">
        {verdict.no_evidence ? <p className="rp-muted">No closest work cited.</p> : null}
        {(verdict.evidence || []).map((e, i) => (
          <div key={i} className="rp-card">
            <div className="rp-strong">{e.paper_id}</div>
            <div>Overlap: {e.overlap}</div>
            <div>Difference: {e.difference}</div>
            {(e.quotes || []).map((q, j) => (
              <div key={j} className={q.verified ? "rp-quote" : "rp-quote rp-struck"}>
                <span>{q.text}</span>{" "}
                <span className="rp-muted">
                  ({q.passage_id}) {q.verified ? "verified" : "not found in source"}
                </span>
              </div>
            ))}
          </div>
        ))}
        {verdict.more ? <p className="rp-muted">{verdict.more}</p> : null}
      </Section>
    </div>
  )
}

function ParamTable({ rows, withRange }) {
  return (
    <div className="rp-table-wrap">
      <table className="rp-table">
        <thead>
          <tr>
            <th>Parameter</th>
            <th>Value</th>
            {withRange ? <th>Allowed range</th> : null}
            {withRange ? <th>Why this range</th> : null}
            {withRange ? <th>Check</th> : null}
          </tr>
        </thead>
        <tbody>
          {(rows || []).map((r, i) => (
            <tr key={i}>
              <td>{r.label}</td>
              <td>{r.value}</td>
              {withRange ? <td>{r.range}</td> : null}
              {withRange ? <td>{r.why}</td> : null}
              {withRange ? <td>{r.check}</td> : null}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function TechnicalDetails({ tech }) {
  return (
    <details className="rp-details">
      <summary>Technical details</summary>
      <ul className="rp-list">
        {tech.experiment_id ? <li>Experiment id: {tech.experiment_id}</li> : null}
        <li>Template: {tech.template}</li>
        <li>Revision: {tech.revision}</li>
        <li>Check rows: {(tech.check_rows || []).join(", ") || "none"}</li>
      </ul>
      <div className="rp-table-wrap">
        <table className="rp-table">
          <thead>
            <tr>
              <th>Field</th>
              <th>Value</th>
              <th>Schema bound</th>
              <th>Set by</th>
            </tr>
          </thead>
          <tbody>
            {(tech.fields || []).map((f, i) => (
              <tr key={i}>
                <td>{f.label}</td>
                <td>{f.value}</td>
                <td>{f.range}</td>
                <td>{f.why}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </details>
  )
}

function ExperimentTab({ exp }) {
  return (
    <div>
      <div className="rp-muted">{exp.breadcrumb}</div>
      <div className="rp-verdict">{exp.title}</div>
      {exp.lead ? <p className="rp-text">{exp.lead}</p> : null}
      <div className="rp-banner-box">{exp.banner}</div>
      <div className="rp-muted">Verdict: {exp.verdict_line}</div>
      {exp.design_note ? <p className="rp-muted">{exp.design_note}</p> : null}
      <Findings items={exp.quote_blockers} />
      <p className="rp-text">
        {exp.passed} passed, {exp.warnings} warnings, {exp.blockers} blockers
      </p>
      {exp.run_grid ? <p className="rp-muted">Run grid: {exp.run_grid}</p> : null}

      <Section title="Parameters">
        {exp.template_notice ? <p className="rp-text">{exp.template_notice}</p> : null}
        {exp.params_intro ? <p className="rp-muted">{exp.params_intro}</p> : null}
        {exp.designer_params && exp.designer_params.length > 0 ? (
          <div>
            <div className="rp-strong">Chosen by the designer</div>
            <ParamTable rows={exp.designer_params} withRange={true} />
          </div>
        ) : null}
        {exp.fixed_params && exp.fixed_params.length > 0 ? (
          <div>
            <div className="rp-strong">Fixed by the template</div>
            <ParamTable rows={exp.fixed_params} withRange={false} />
          </div>
        ) : null}
        {exp.compute ? <p className="rp-muted">Compute: {exp.compute}</p> : null}
      </Section>

      <Section title="Critic checks">
        <div className="rp-table-wrap">
          <table className="rp-table">
            <thead>
              <tr>
                <th>Check</th>
                <th>Status</th>
              </tr>
            </thead>
            <tbody>
              {(exp.checks || []).map((c, i) => (
                <tr key={i}>
                  <td>{c.label}</td>
                  <td>{c.status}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <Findings items={exp.findings} />
      </Section>

      {(exp.design || []).map((d, i) => (
        <Section key={i} title={d.title}>
          {d.body.length > 1 ? (
            <Lines items={d.body} />
          ) : (
            d.body.map((t, j) => (
              <p key={j} className="rp-text">
                {t}
              </p>
            ))
          )}
          <Findings items={d.findings} />
        </Section>
      ))}
      {exp.more ? <p className="rp-muted">{exp.more}</p> : null}
      {exp.technical ? <TechnicalDetails tech={exp.technical} /> : null}
    </div>
  )
}

export default function ResearchPanel() {
  const p = props || {}
  const selected = p.selected || "plan"
  const content = { plan: p.plan, verdict: p.verdict, experiment: p.experiment }
  const statusClass = p.state === "stopped" ? "rp-status rp-state-stopped" : "rp-status"
  return (
    <div className="rp-root">
      <div className="rp-header">
        {p.demo ? <Badge variant="secondary">Demo run</Badge> : null}
        <span className={statusClass}>{p.banner}</span>
      </div>
      {p.error ? <div className="rp-error">{p.error}</div> : null}
      <Tabs key={p.rev} defaultValue={selected}>
        <TabsList>
          {Object.keys(TAB_LABELS).map((key) => (
            <TabsTrigger key={key} value={key} disabled={!content[key]}>
              {TAB_LABELS[key]}
            </TabsTrigger>
          ))}
        </TabsList>
        <TabsContent value="plan">{p.plan ? <PlanTab plan={p.plan} /> : null}</TabsContent>
        <TabsContent value="verdict">
          {p.verdict ? <VerdictTab verdict={p.verdict} /> : null}
        </TabsContent>
        <TabsContent value="experiment">
          {p.experiment ? <ExperimentTab exp={p.experiment} /> : null}
        </TabsContent>
      </Tabs>
    </div>
  )
}
