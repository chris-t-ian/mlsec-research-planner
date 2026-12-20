import { Tabs, TabsList, TabsTrigger, TabsContent } from "@/components/ui/tabs"
import { Badge } from "@/components/ui/badge"

// Research workspace panel. Data only: every string comes from props and is rendered as a
// React text child. Nothing here is clickable, no state is kept (every update remounts the
// element, so the selected tab comes from props). Styling: rp- classes in public/custom.css.

const TAB_LABELS = { plan: "Plan", verdict: "Verdict", experiment: "Experiment", report: "Report" }

const PHASE_CLASS = {
  pending: "rp-phase rp-phase-pending",
  running: "rp-phase rp-phase-running",
  waiting: "rp-phase rp-phase-waiting",
  done: "rp-phase rp-phase-done",
  stopped: "rp-phase rp-phase-stopped",
}
const PHASE_WORD = { running: "running", waiting: "waiting", done: "done", stopped: "stopped" }

// The live stepper: fixed phase labels and typed notes from props, plain text only.
function Stepper({ phases }) {
  if (!phases || phases.length === 0) return null
  return (
    <ol className="rp-stepper">
      {phases.map((ph) => (
        <li key={ph.key} className={PHASE_CLASS[ph.status] || PHASE_CLASS.pending}>
          <span className="rp-phase-label">{ph.label}</span>
          {PHASE_WORD[ph.status] ? <span className="rp-phase-word">{PHASE_WORD[ph.status]}</span> : null}
          {ph.note ? <span className="rp-phase-note">{ph.note}</span> : null}
        </li>
      ))}
    </ol>
  )
}

// Free text with optional emphasis: spans are {t, s} pieces ("i" italic, "b" bold). Each piece is
// a React text child of em / strong / span; no HTML string is ever built.
function Rich({ text, spans }) {
  if (!spans || spans.length === 0) return <span>{text}</span>
  return (
    <span>
      {spans.map((sp, i) =>
        sp.s === "i" ? (
          <em key={i}>{sp.t}</em>
        ) : sp.s === "b" ? (
          <strong key={i}>{sp.t}</strong>
        ) : (
          <span key={i}>{sp.t}</span>
        )
      )}
    </span>
  )
}

function Section({ title, children }) {
  return (
    <div className="rp-section">
      <div className="rp-heading">{title}</div>
      {children}
    </div>
  )
}

function Lines({ items, spans }) {
  return (
    <ul className="rp-list">
      {(items || []).map((t, i) => (
        <li key={i}>
          <Rich text={t} spans={spans ? spans[i] : null} />
        </li>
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
        <p className="rp-text rp-lead">{plan.idea}</p>
      </Section>
      {plan.restated ? (
        <Section title="How I understood it">
          <p className="rp-text">
            <Rich text={plan.restated} spans={plan.restated_spans} />
          </p>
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
        <Section title="Questions">
          {plan.questions.map((q, i) => (
            <div key={i} className="rp-card rp-question">
              <div className="rp-question-head">
                <span className="rp-number">{i + 1}</span>
                <span className="rp-strong">
                  {q.label}: {q.question}
                </span>
              </div>
              <div className="rp-muted">Queries</div>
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

function VerdictTab({ verdict, developer }) {
  return (
    <div>
      <div className="rp-verdict-head">{verdict.head}</div>
      {verdict.confidence ? <div className="rp-muted">Confidence: {verdict.confidence}</div> : null}
      {verdict.help ? <p className="rp-text rp-help">{verdict.help}</p> : null}
      <Section title="Closest work">
        {verdict.no_evidence ? <p className="rp-muted">No closest work cited.</p> : null}
        {(verdict.evidence || []).map((e, i) => (
          <div key={i} className="rp-card">
            <div className="rp-strong">{e.label || e.paper_id}</div>
            {developer && e.label && e.label !== e.paper_id ? (
              <div className="rp-muted">{e.paper_id}</div>
            ) : null}
            <div>
              <span className="rp-label">Overlap:</span> <Rich text={e.overlap} spans={e.overlap_spans} />
            </div>
            <div>
              <span className="rp-label">Difference:</span>{" "}
              <Rich text={e.difference} spans={e.difference_spans} />
            </div>
            {(e.quotes || []).map((q, j) => (
              <div key={j} className={q.verified ? "rp-quote" : "rp-quote rp-struck"}>
                <Rich text={q.text} spans={q.spans} />
                <div className="rp-quote-meta">
                  <span className="rp-muted">({developer ? q.passage_id : q.source || q.passage_id})</span>{" "}
                  <Badge variant={q.verified ? "secondary" : "outline"}>
                    {q.verified ? "verified" : "not found in source"}
                  </Badge>
                </div>
              </div>
            ))}
          </div>
        ))}
        {verdict.more ? <p className="rp-muted">{verdict.more}</p> : null}
      </Section>
    </div>
  )
}

function Row({ label, value, allowed, why, check }) {
  return (
    <div className="rp-row">
      <div className="rp-row-label">{label}</div>
      {value ? <div className="rp-row-value">{value}</div> : null}
      {allowed ? <div className="rp-muted">Allowed: {allowed}</div> : null}
      {why ? <div className="rp-muted">Why: {why}</div> : null}
      {check ? (
        <div className="rp-row-badge">
          <Badge variant="outline">{check}</Badge>
        </div>
      ) : null}
    </div>
  )
}

// Parameters as a table with columns (Parameter, Value, Allowed, Why) built from flex rows with
// relative widths: the cells wrap, so the panel never scrolls sideways.
function ParamRows({ rows, withRange }) {
  return (
    <div className="rp-params" role="table">
      <div className="rp-prow rp-phead" role="row">
        <div className="rp-pcell rp-pname" role="columnheader">
          Parameter
        </div>
        <div className="rp-pcell rp-pvalue" role="columnheader">
          Value
        </div>
        {withRange ? (
          <div className="rp-pcell rp-prange" role="columnheader">
            Allowed
          </div>
        ) : null}
        {withRange ? (
          <div className="rp-pcell rp-pwhy" role="columnheader">
            Why
          </div>
        ) : null}
      </div>
      {(rows || []).map((r, i) => (
        <div key={i} className="rp-prow" role="row">
          <div className="rp-pcell rp-pname" role="cell">
            <div className="rp-row-label">{r.label}</div>
            {withRange && r.check ? (
              <div className="rp-row-badge">
                <Badge variant="outline">{r.check}</Badge>
              </div>
            ) : null}
          </div>
          <div className="rp-pcell rp-pvalue" role="cell">
            {r.value}
          </div>
          {withRange ? (
            <div className="rp-pcell rp-prange rp-muted" role="cell">
              {r.range}
            </div>
          ) : null}
          {withRange ? (
            <div className="rp-pcell rp-pwhy rp-muted" role="cell">
              {r.why}
            </div>
          ) : null}
        </div>
      ))}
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
      <div className="rp-rows">
        {(tech.fields || []).map((f, i) => (
          <Row key={i} label={f.label} value={f.value} allowed={f.range} why={f.why} />
        ))}
      </div>
    </details>
  )
}

const TAG_CLASS = {
  pass: "rp-svg-tag rp-svg-pass",
  warning: "rp-svg-tag rp-svg-warning",
  blocker: "rp-svg-tag rp-svg-blocker",
  not_applicable: "rp-svg-tag rp-svg-muted",
  not_run: "rp-svg-tag rp-svg-muted",
}

// One experiment diagram as SVG built from React elements only. Props come from the typed
// DiagramSpec (app/diagram_model.py): positions, text and arrowhead paths are data; the colours
// are rp-svg classes (theme variables). It is laid out for the panel width (viewBox 420 wide) and
// scales to its box, so it never scrolls sideways.
function Diagram({ d }) {
  return (
    <div className="rp-diagram-block">
      <div className="rp-strong">{d.title}</div>
      <div className="rp-diagram">
        <svg
          className="rp-svg"
          role="img"
          aria-label={d.title}
          width="100%"
          viewBox={"0 0 " + d.width + " " + d.height}
        >
          {(d.bands || []).map((b) => (
            <g key={b.id}>
              <rect className="rp-svg-band" x={b.x} y={b.y} width={b.w} height={b.h} rx="6" />
              {b.lines && b.lines.length > 0 ? (
                b.lines.map((l, j) => (
                  <text key={j} className="rp-svg-muted-text" x={l.x} y={l.y}>
                    {l.t}
                  </text>
                ))
              ) : (
                <text className="rp-svg-muted-text" x={b.tx} y={b.ty}>
                  {b.label}
                </text>
              )}
            </g>
          ))}
          {(d.edges || []).map((e, i) => (
            <g key={i}>
              <path className="rp-svg-edge" d={e.d} />
              <path className="rp-svg-head" d={e.head} />
              {e.label ? (
                <text className="rp-svg-muted-text" x={e.lx} y={e.ly} textAnchor={e.anchor}>
                  {e.label}
                </text>
              ) : null}
            </g>
          ))}
          {(d.nodes || []).map((n) => (
            <g key={n.id}>
              <rect className="rp-svg-node" x={n.x} y={n.y} width={n.w} height={n.h} rx="6" />
              {n.lines.map((l, i) => (
                <text key={i} className="rp-svg-text" x={l.x} y={l.y} textAnchor="middle">
                  {l.t}
                </text>
              ))}
              {n.tag ? (
                <g>
                  <rect
                    className={TAG_CLASS[n.tag.status] || TAG_CLASS.not_run}
                    x={n.tag.x}
                    y={n.tag.y}
                    width={n.tag.w}
                    height={n.tag.h}
                    rx="4"
                  />
                  <text className="rp-svg-text" x={n.tag.tx} y={n.tag.ty}>
                    {n.tag.text}
                  </text>
                </g>
              ) : null}
            </g>
          ))}
          {(d.labels || []).map((lb, i) => (
            <g key={i}>
              {lb.lines.map((l, j) => (
                <text key={j} className="rp-svg-text" x={l.x} y={l.y}>
                  {l.t}
                </text>
              ))}
            </g>
          ))}
        </svg>
      </div>
      {d.truncated ? <p className="rp-muted">{d.truncated}</p> : null}
    </div>
  )
}

function ExperimentTab({ exp }) {
  return (
    <div>
      <div className="rp-breadcrumb">{exp.breadcrumb}</div>
      <div className="rp-title">{exp.title}</div>
      {exp.lead ? (
        <p className="rp-lead">
          <Rich text={exp.lead} spans={exp.lead_spans} />
        </p>
      ) : null}
      <div className="rp-callout">{exp.banner}</div>
      <div className="rp-text">
        <span className="rp-label">Verdict:</span> {exp.verdict_line}
      </div>
      {exp.design_note ? <p className="rp-muted">{exp.design_note}</p> : null}
      <Findings items={exp.quote_blockers} />
      <div className="rp-chips rp-counts">
        {(exp.count_labels || []).map((t, i) => (
          <Badge key={i} variant="secondary">
            {t}
          </Badge>
        ))}
      </div>
      {exp.run_grid ? <p className="rp-muted">Run grid: {exp.run_grid}</p> : null}

      {(exp.diagrams || []).length > 0 || exp.diagram_note ? (
        <Section title="Diagrams">
          {(exp.diagrams || []).map((d, i) => (
            <Diagram key={i} d={d} />
          ))}
          {exp.diagram_note ? <p className="rp-muted">{exp.diagram_note}</p> : null}
        </Section>
      ) : null}

      <Section title="Parameters">
        {exp.template_notice ? <p className="rp-text">{exp.template_notice}</p> : null}
        {exp.params_intro ? <p className="rp-muted">{exp.params_intro}</p> : null}
        {exp.designer_params && exp.designer_params.length > 0 ? (
          <div>
            <div className="rp-strong">Chosen by the designer</div>
            <ParamRows rows={exp.designer_params} withRange={true} />
          </div>
        ) : null}
        {exp.fixed_params && exp.fixed_params.length > 0 ? (
          <div>
            <div className="rp-strong">Fixed by the template</div>
            <ParamRows rows={exp.fixed_params} withRange={false} />
          </div>
        ) : null}
        {exp.compute ? <p className="rp-muted">Compute: {exp.compute}</p> : null}
      </Section>

      <Section title="Critic checks">
        <div className="rp-rows">
          {(exp.checks || []).map((c, i) => (
            <Row key={i} label={c.label} value={c.status} />
          ))}
        </div>
        <Findings items={exp.findings} />
      </Section>

      {(exp.design || []).map((d, i) => (
        <Section key={i} title={d.title}>
          {d.body.length > 1 ? (
            <Lines items={d.body} spans={d.body_spans} />
          ) : (
            d.body.map((t, j) => (
              <p key={j} className="rp-text">
                <Rich text={t} spans={d.body_spans ? d.body_spans[j] : null} />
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

function ReportTab({ report }) {
  return (
    <div className="rp-section">
      <p className="rp-text">{report.status}</p>
      {report.cost ? <p className="rp-text">{report.cost}</p> : null}
      <p className="rp-muted">{report.note}</p>
    </div>
  )
}

export default function Workspace() {
  const p = props || {}
  const selected = p.selected || "plan"
  const content = { plan: p.plan, verdict: p.verdict, experiment: p.experiment, report: p.report }
  const statusClass = p.state === "stopped" ? "rp-status rp-state-stopped" : "rp-status"
  return (
    <div className="rp-root">
      <div className="rp-callout rp-header">
        {p.demo ? <Badge variant="secondary">Demo run</Badge> : null}
        <span className={statusClass}>{p.banner}</span>
      </div>
      <Stepper phases={p.phases} />
      {p.error ? <div className="rp-error">{p.error}</div> : null}
      <Tabs key={p.select_rev} defaultValue={selected}>
        <TabsList>
          {Object.keys(TAB_LABELS).map((key) => (
            <TabsTrigger key={key} value={key} disabled={!content[key]}>
              {TAB_LABELS[key]}
            </TabsTrigger>
          ))}
        </TabsList>
        <TabsContent value="plan">{p.plan ? <PlanTab plan={p.plan} /> : null}</TabsContent>
        <TabsContent value="verdict">
          {p.verdict ? <VerdictTab verdict={p.verdict} developer={p.developer === true} /> : null}
        </TabsContent>
        <TabsContent value="experiment">
          {p.experiment ? <ExperimentTab exp={p.experiment} /> : null}
        </TabsContent>
        <TabsContent value="report">
          {p.report ? <ReportTab report={p.report} /> : null}
        </TabsContent>
      </Tabs>
    </div>
  )
}
