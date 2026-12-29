"use client";

import { useEffect, useState } from "react";
import { decide, getCase } from "@/lib/api";
import type { Case, Decision } from "@/lib/types";

const NAMES: Record<string, string> = {
  variable_cost: "Monthly cost to serve a customer",
  cac: "Cost to win a customer",
  lifetime_months: "Months a customer stays",
  fixed_cost: "Setup and compliance cost",
  price_sensitivity: "Price sensitivity",
};
const label = (key: string) => NAMES[key] ?? key;
const number = (x: number) => x.toLocaleString("en", { maximumFractionDigits: x < 10 ? 1 : 0 });
const tone = (status: string) => status.replace(/\W/g, "").toLowerCase();

export default function CaseView({
  id,
  onRun,
}: {
  id: string;
  onRun?: () => void; // missing when no model is connected or a run is in progress
}) {
  const [data, setData] = useState<Case | null>(null);
  const [decision, setDecision] = useState<Decision | null>(null);
  const [explanation, setExplanation] = useState<string[]>([]);
  const [prices, setPrices] = useState<Record<string, number>>({});
  const [removed, setRemoved] = useState<string[]>([]);
  const [error, setError] = useState("");

  useEffect(() => {
    let current = true;
    getCase(id).then(
      (r) => current && (setData(r.case), setDecision(r.decision)),
      (e: Error) => current && setError(e.message),
    );
    return () => {
      current = false;
    };
  }, [id]);

  useEffect(() => {
    if (!data) return;
    const controller = new AbortController();
    decide(id, { prices, removed_evidence: removed }, controller.signal).then(
      (r) => {
        setDecision(r.decision);
        setExplanation(r.explanation);
        setError("");
      },
      (e: Error) => e.name !== "AbortError" && setError(e.message),
    );
    return () => controller.abort();
  }, [data, id, prices, removed]);

  if (!data || !decision) return <p role={error ? "alert" : "status"}>{error || "Loading…"}</p>;

  const { scenario } = data;
  const money = (x: number) =>
    `${x < 0 ? "-" : ""}${scenario.currency}${Math.abs(x).toLocaleString("en", { maximumFractionDigits: 0 })}`;
  const edited = Object.keys(prices).length > 0 || removed.length > 0;
  const top = decision.markets[0];
  const next = decision.next_experiment;

  return (
    <>
      <p className="lead">
        {scenario.product}, for {scenario.customer.toLowerCase()}. Budget: {money(scenario.budget)}.
        {data.evidence.some((e) => e.synthetic) && " All figures are illustrative."}
      </p>
      <p className="source">
        {data.model === "fake"
          ? "Sample answer, not from a real model."
          : `Analysed by ${data.model}.`}{" "}
        {onRun && (
          <button className="link" onClick={onRun}>
            Run the agents again
          </button>
        )}
      </p>
      {error && <p role="alert">{error}</p>}

      <section className={`verdict ${tone(decision.status)}`} aria-live="polite">
        <div>
          <h2>{decision.status}</h2>
          <p>
            <strong>{decision.market}.</strong> {decision.reason}
          </p>
        </div>
        <dl>
          <div>
            <dt>Loss if one assumption is wrong</dt>
            <dd>{money(decision.money_at_risk)}</dd>
          </div>
          {next && (
            <div>
              <dt>Cost to test first</dt>
              <dd>{money(next.experiment.cost)}</dd>
            </div>
          )}
        </dl>
      </section>

      {edited && (
        <section>
          <div className="row">
            <h2>What your change did</h2>
            <button onClick={() => (setPrices({}), setRemoved([]))}>Undo changes</button>
          </div>
          <ul>
            {explanation.map((line) => (
              <li key={line}>{line}</li>
            ))}
          </ul>
        </section>
      )}

      <section>
        <h2>Markets</h2>
        <div className="scroll">
          <table>
            <thead>
              <tr>
                <th>Market</th>
                <th>Monthly price</th>
                <th>Result</th>
                <th className="num">Expected return</th>
                <th className="num">Months to recover cost to win</th>
              </tr>
            </thead>
            <tbody>
              {scenario.markets.map((m) => {
                const r = decision.markets.find((x) => x.market === m.name)!;
                const price = prices[m.name] ?? m.price;
                return (
                  <tr key={m.name}>
                    <th scope="row">{m.name}</th>
                    <td>
                      <input
                        type="range"
                        aria-label={`Monthly price in ${m.name}`}
                        min={Math.max(1, Math.round(m.price * 0.2))}
                        max={Math.round(m.price * 3)}
                        value={price}
                        onChange={(e) => setPrices({ ...prices, [m.name]: Number(e.target.value) })}
                      />{" "}
                      {money(price)}
                    </td>
                    <td>
                      <span className={`tag ${tone(r.status)}`}>{r.status}</span>
                    </td>
                    <td className="num">{money(r.base_return)}</td>
                    <td className="num">
                      {r.payback_months === null ? "Never" : number(r.payback_months)}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </section>

      <section>
        <h2>Assumptions in {top.market}</h2>
        <div className="scroll">
          <table>
            <thead>
              <tr>
                <th>Assumption</th>
                <th>Evidence</th>
                <th className="num">Estimate</th>
                <th className="num">Possible range</th>
                <th className="num">Result reverses at</th>
              </tr>
            </thead>
            <tbody>
              {[...top.assumptions]
                .sort((a, b) => b.flip_chance - a.flip_chance)
                .map((a) => (
                  <tr key={a.key} className={a.critical ? "critical" : undefined}>
                    <th scope="row">{label(a.key)}</th>
                    <td>{a.support}</td>
                    <td className="num">{number(a.base)}</td>
                    <td className="num">
                      {number(a.low)} to {number(a.high)}
                    </td>
                    <td className="num">
                      {a.flip_value === null ? "Outside range" : number(a.flip_value)}
                    </td>
                  </tr>
                ))}
            </tbody>
          </table>
        </div>
      </section>

      {top.experiments.length > 0 && (
        <section>
          <h2>What to test, in order</h2>
          <ol className="tests">
            {top.experiments.map((x) => (
              <li key={x.experiment.id}>
                <h3>{x.experiment.name}</h3>
                <p>{x.experiment.method}</p>
                <p>
                  {money(x.experiment.cost)}, {x.experiment.days} days. Launch only if{" "}
                  {label(x.experiment.key).toLowerCase()} is {x.pass_if} {number(x.flip_value)}.
                </p>
              </li>
            ))}
          </ol>
        </section>
      )}

      {data.challenges.length > 0 && (
        <section>
          <h2>Reviewer’s concerns</h2>
          <ul>
            {data.challenges.map((c) => (
              <li key={c.market + c.key + c.issue}>
                <strong>
                  {c.market}, {label(c.key).toLowerCase()}:
                </strong>{" "}
                {c.issue}
              </li>
            ))}
          </ul>
        </section>
      )}

      <section>
        <h2>Evidence</h2>
        <p>
          {data.evidence.length
            ? "Untick a source to see what happens without it."
            : "You gave no facts, so every number above is a guess."}
        </p>
        <ul className="evidence">
          {data.evidence.map((e) => (
            <li key={e.id}>
              <label>
                <input
                  type="checkbox"
                  checked={!removed.includes(e.id)}
                  onChange={() =>
                    setRemoved(
                      removed.includes(e.id)
                        ? removed.filter((x) => x !== e.id)
                        : [...removed, e.id],
                    )
                  }
                />
                <span>
                  {e.claim}
                  <small>
                    {e.market}, {e.kind === "direct" ? "measured directly" : "from similar products"}.{" "}
                    {e.url ? <a href={e.url}>{e.source}</a> : e.source}
                  </small>
                </span>
              </label>
            </li>
          ))}
        </ul>
      </section>
    </>
  );
}
