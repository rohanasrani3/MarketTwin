"use client";

import { useState } from "react";
import type { Launch } from "@/lib/types";

const MAX_MARKETS = 4;
const MAX_FACTS = 30;

export default function LaunchForm({
  live,
  running,
  onSubmit,
  onCancel,
}: {
  live: boolean;
  running: boolean;
  onSubmit: (launch: Launch) => void;
  onCancel: () => void;
}) {
  const [markets, setMarkets] = useState([0]);
  const [problem, setProblem] = useState("");

  const submit = (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const text = (name: string) => String(form.get(name) ?? "").trim();
    const facts = text("facts")
      .split("\n")
      .map((line) => line.trim())
      .filter(Boolean);
    const chosen = markets.map((m) => ({
      name: text(`market-${m}`),
      price: Number(text(`price-${m}`)),
    }));

    if (new Set(chosen.map((m) => m.name)).size < chosen.length)
      return setProblem("Give each market a different name.");
    if (facts.length > MAX_FACTS) return setProblem(`Use ${MAX_FACTS} facts or fewer.`);
    if (facts.some((f) => f.length > 500))
      return setProblem("Keep each fact under 500 characters. Split long ones over two lines.");
    setProblem("");
    onSubmit({
      name: text("name"),
      product: text("product"),
      customer: text("customer"),
      currency: text("currency"),
      budget: Number(text("budget")),
      markets: chosen,
      facts,
    });
  };

  return (
    <form onSubmit={submit}>
      <h2>Test your own launch</h2>
      {!live && (
        <p className="notice">
          This needs a real model. Set MT_LLM_MODE=live and add your key in the .env file, then
          restart the backend.
        </p>
      )}

      <label>
        Name
        <input name="name" required maxLength={80} />
      </label>
      <label>
        What are you selling?
        <input
          name="product"
          required
          maxLength={500}
          placeholder="A coached home-workout app, paid monthly"
        />
      </label>
      <label>
        Who is it for?
        <input name="customer" required maxLength={500} placeholder="Office workers aged 25 to 40" />
      </label>
      <div className="fields">
        <label>
          Currency
          <input name="currency" required maxLength={5} defaultValue="HK$" size={5} />
        </label>
        <label>
          Launch budget
          <input name="budget" type="number" required min={1} step="any" />
        </label>
      </div>

      <fieldset>
        <legend>Markets you are considering</legend>
        {markets.map((m, i) => (
          <div className="fields" key={m}>
            <label>
              Market
              <input name={`market-${m}`} required maxLength={80} />
            </label>
            <label>
              Monthly price
              <input name={`price-${m}`} type="number" required min={0.01} step="any" />
            </label>
            {markets.length > 1 && (
              <button
                type="button"
                aria-label={`Remove market ${i + 1}`}
                onClick={() => setMarkets(markets.filter((x) => x !== m))}
              >
                Remove
              </button>
            )}
          </div>
        ))}
        {markets.length < MAX_MARKETS && (
          <button type="button" onClick={() => setMarkets([...markets, Math.max(...markets) + 1])}>
            Add a market
          </button>
        )}
      </fieldset>

      <label>
        What do you already know? One fact per line, with where it came from.
        <textarea
          name="facts"
          rows={7}
          placeholder={
            "HK$1,200 of Instagram ads brought 6 paying sign-ups in March\nHosting and support cost HK$19 per user per month (last three bills)"
          }
        />
      </label>
      <p className="lead">
        Include costs, sign-ups, renewals and quotes. Anything you leave out is treated as a guess.
        Your entries are sent to the AI model provider and saved on this computer.
      </p>

      {problem && (
        <p role="alert" className="notice">
          {problem}
        </p>
      )}
      <div className="fields">
        <button className="primary" disabled={!live || running}>
          {running ? "Analysing…" : "Find what to test"}
        </button>
        <button type="button" onClick={onCancel}>
          Cancel
        </button>
      </div>
    </form>
  );
}
