"use client";

import { useEffect, useState } from "react";
import { getScenarios } from "@/lib/api";
import CaseView from "./case-view";

export default function Home() {
  const [scenarios, setScenarios] = useState<{ id: string; name: string }[]>([]);
  const [selected, setSelected] = useState("fitness-app");
  const [error, setError] = useState("");

  useEffect(() => {
    getScenarios().then(setScenarios, (e: Error) => setError(e.message));
  }, []);

  return (
    <main>
      <header className="top">
        <h1>MarketTwin</h1>
        <label>
          Launch{" "}
          <select value={selected} onChange={(e) => setSelected(e.target.value)}>
            {scenarios.map((s) => (
              <option key={s.id} value={s.id}>
                {s.name}
              </option>
            ))}
          </select>
        </label>
      </header>
      {error ? <p role="alert">{error}</p> : <CaseView key={selected} id={selected} />}
    </main>
  );
}
