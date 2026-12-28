import { useEffect, useState } from "react";

const STAGES = [
  ["search", "Search"],
  ["screening", "Screening"],
  ["extraction", "Extraction"],
  ["comparison", "Comparison"],
  ["gaps", "Research gaps"],
  ["verification", "Verification"],
  ["approval", "Your approval"],
];

async function api(path, body) {
  const res = await fetch(`/api${path}`, body && {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const data = await res.json().catch(() => null);
  if (!res.ok || !data) {
    const detail = data?.detail;
    throw new Error(typeof detail === "string" ? detail : `Request failed (${res.status}). Is the backend running?`);
  }
  return data;
}

export default function App() {
  const [run, setRun] = useState(null);
  const [error, setError] = useState("");

  const act = async (path, body) => {
    setError("");
    try {
      setRun(await api(path, body));
    } catch (e) {
      setError(e.message);
    }
  };

  // Refresh ke baad bhi run wapas aa jaye
  useEffect(() => {
    const id = window.location.hash.slice(1);
    if (id) act(`/runs/${id}`);
  }, []);

  useEffect(() => {
    if (run) window.location.hash = run.id;
  }, [run?.id]);

  const busy = run && (run.status === "running" || run.baseline_status === "running");
  useEffect(() => {
    if (!busy) return;
    const timer = setInterval(() => act(`/runs/${run.id}`), 2000);
    return () => clearInterval(timer);
  }, [busy, run?.id]);

  const reset = () => {
    window.location.hash = "";
    setRun(null);
    setError("");
  };

  if (!run) {
    return (
      <div className="landing">
        <aside className="intro">
          <h1>Literature Review Agents</h1>
          <p>
            A human-supervised multi-agent system that searches, screens, compares and verifies research
            papers to suggest evidence-backed research gaps.
          </p>
        </aside>
        <section className="start">
          <div className="start-inner">
            {error && <p className="alert">{error}</p>}
            <StartForm onStart={(body) => act("/runs", body)} />
          </div>
        </section>
      </div>
    );
  }

  return (
    <main>
      <header>
        <h1>Literature Review Agents</h1>
        <button className="secondary" onClick={reset}>New review</button>
      </header>
      {error && <p className="alert">{error}</p>}
      <h2>{run.question}</h2>
      <Progress run={run} />
      {run.error && <p className="alert">{run.error}</p>}
      {run.warnings.map((w, i) => <p className="note" key={i}>{w}</p>)}
      {run.status === "awaiting_screening" && (
        <ScreeningReview run={run} onSubmit={(decisions) => act(`/runs/${run.id}/screening`, { decisions })} />
      )}
      {run.gaps.length > 0 && (
        <Gaps run={run} onApprove={(ids) => act(`/runs/${run.id}/approve`, { rejected_gap_ids: ids })} />
      )}
      {run.status === "done" && <Done run={run} onCompare={() => act(`/runs/${run.id}/baseline`, {})} />}
      {run.comparison && <Comparison data={run.comparison} />}
      {run.extractions.length > 0 && <Extractions rows={run.extractions} />}
      {run.papers.length > 0 && <Papers papers={run.papers} />}
    </main>
  );
}

function StartForm({ onStart }) {
  const [form, setForm] = useState({
    question: "",
    include_criteria: "",
    exclude_criteria: "",
    max_papers: 15,
    use_verification: true,
  });
  const set = (key) => (e) =>
    setForm({ ...form, [key]: e.target.type === "checkbox" ? e.target.checked : e.target.value });

  return (
    <form
      className="card"
      onSubmit={(e) => {
        e.preventDefault();
        onStart({ ...form, max_papers: Number(form.max_papers) });
      }}
    >
      <label>
        Research question
        <textarea required minLength={10} maxLength={500} value={form.question} onChange={set("question")}
          placeholder="Can multi-agent LLM systems identify research gaps reliably?" />
      </label>
      <label>
        Include papers if
        <input value={form.include_criteria} onChange={set("include_criteria")} placeholder="Uses LLMs for literature review" />
      </label>
      <label>
        Exclude papers if
        <input value={form.exclude_criteria} onChange={set("exclude_criteria")} placeholder="Opinion pieces" />
      </label>
      <label>
        Number of papers (3 to 40)
        <input type="number" min="3" max="40" value={form.max_papers} onChange={set("max_papers")} />
      </label>
      <label className="row">
        <input type="checkbox" checked={form.use_verification} onChange={set("use_verification")} />
        Use the Verification Agent
      </label>
      <button>Start review</button>
    </form>
  );
}

function Progress({ run }) {
  const current = run.stage === "done" ? STAGES.length : STAGES.findIndex(([key]) => key === run.stage);
  return (
    <>
      <ol className="stages">
        {STAGES.map(([key, name], i) => {
          const skipped = key === "verification" && !run.use_verification;
          const state = skipped ? "skipped" : i < current ? "complete" : i === current ? "current" : "";
          return <li key={key} className={state}>{name}</li>;
        })}
      </ol>
      <p className="note">
        {run.status.replace("_", " ")} · {run.usage.calls} LLM calls · {run.usage.tokens.toLocaleString()} tokens
      </p>
    </>
  );
}

function ScreeningReview({ run, onSubmit }) {
  const pending = run.papers.filter((p) => p.decision === "uncertain");
  const [choices, setChoices] = useState({});
  const ready = pending.every((p) => p.id in choices);

  return (
    <section className="card">
      <h3>You decide: {pending.length} uncertain paper(s)</h3>
      {pending.map((p) => (
        <article key={p.id}>
          <h4>{p.id}. {p.title} ({p.year})</h4>
          <p className="note">Agent: {p.reason}</p>
          <details><summary>Abstract</summary><p>{p.abstract}</p></details>
          {[["Include", true], ["Exclude", false]].map(([label, value]) => (
            <label className="row inline" key={label}>
              <input type="radio" name={p.id} checked={choices[p.id] === value}
                onChange={() => setChoices({ ...choices, [p.id]: value })} />
              {label}
            </label>
          ))}
        </article>
      ))}
      <button disabled={!ready} onClick={() => onSubmit(choices)}>Continue</button>
    </section>
  );
}

function Gaps({ run, onApprove }) {
  const [rejected, setRejected] = useState([]);
  const reviewing = run.status === "awaiting_approval";
  const toggle = (id) => setRejected(rejected.includes(id) ? rejected.filter((x) => x !== id) : [...rejected, id]);

  return (
    <section className="card">
      <h3>Research gaps</h3>
      {run.gaps.map((g) => (
        <article key={g.id}>
          <h4>{g.title} <span className={`tag ${g.status}`}>{g.status}</span></h4>
          <p>{g.description}</p>
          <ul>
            {g.evidence.map((e, i) => (
              <li key={i}>
                <b>{e.paper_id}</b>: {e.claim}
                <blockquote>{e.quote}</blockquote>
                {e.problem && <p className="problem">Not verified: {e.problem}</p>}
              </li>
            ))}
          </ul>
          {reviewing && (
            <label className="row">
              <input type="checkbox" checked={rejected.includes(g.id)} onChange={() => toggle(g.id)} />
              Remove this gap
            </label>
          )}
        </article>
      ))}
      {reviewing && <button onClick={() => onApprove(rejected)}>Approve final review</button>}
    </section>
  );
}

function Done({ run, onCompare }) {
  const b = run.baseline;
  const running = run.baseline_status === "running";
  const rows = [
    ["Gaps proposed", "gaps"],
    ["Fully supported gaps", "supported_gaps"],
    ["Citations", "citations"],
    ["Valid citations", "valid_citations"],
    ["LLM calls", "calls"],
    ["Tokens", "tokens"],
  ];
  return (
    <section className="card">
      <h3>Final review approved</h3>
      <p><a href={`/api/runs/${run.id}/export`}>Download as Markdown</a></p>
      <button className="secondary" disabled={running} onClick={onCompare}>
        {running ? "Running comparison..." : "Compare with a single LLM"}
      </button>
      {run.baseline_status?.startsWith("error") && <p className="alert">{run.baseline_status}</p>}
      {b && (
        <>
          <table>
            <thead><tr><th>Measure</th><th>Single LLM</th><th>Multi-agent</th></tr></thead>
            <tbody>
              {rows.map(([label, key]) => (
                <tr key={key}><td>{label}</td><td>{b.single[key]}</td><td>{b.multi[key]}</td></tr>
              ))}
            </tbody>
          </table>
          <p className="note">
            Token budgets are not equalised, and the same model does the judging. Use expert ratings for your final results.
          </p>
        </>
      )}
    </section>
  );
}

function Comparison({ data }) {
  return (
    <details className="card">
      <summary>Comparison of studies</summary>
      {Object.entries(data).map(([name, items]) => (
        <div key={name}>
          <h4>{name}</h4>
          <ul>{items.map((x, i) => <li key={i}>{x}</li>)}</ul>
        </div>
      ))}
    </details>
  );
}

function Extractions({ rows }) {
  const fields = ["id", "objective", "method", "data_or_tools", "findings", "limitations"];
  return (
    <details className="card">
      <summary>Extracted information</summary>
      <div className="scroll">
        <table>
          <thead><tr>{fields.map((f) => <th key={f}>{f.replaceAll("_", " ")}</th>)}</tr></thead>
          <tbody>
            {rows.map((r) => <tr key={r.id}>{fields.map((f) => <td key={f}>{String(r[f] ?? "")}</td>)}</tr>)}
          </tbody>
        </table>
      </div>
    </details>
  );
}

function Papers({ papers }) {
  return (
    <details className="card">
      <summary>Papers found ({papers.length})</summary>
      <ul>
        {papers.map((p) => (
          <li key={p.id}>
            <b>{p.id}</b>{" "}
            {/^https?:/.test(p.url) ? <a href={p.url} target="_blank" rel="noreferrer">{p.title}</a> : p.title}
            {" "}({p.year}, {p.source})
            {p.decision && <span className={`tag ${p.decision}`}>{p.decision}</span>}
          </li>
        ))}
      </ul>
    </details>
  );
}
