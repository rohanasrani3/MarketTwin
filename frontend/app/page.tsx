"use client";

import { useCallback, useEffect, useState } from "react";
import { getJob, getOverview, startAgain, startLaunch } from "@/lib/api";
import type { Job, Overview } from "@/lib/types";
import CaseView from "./case-view";
import LaunchForm from "./launch-form";

const STEPS: Record<string, string> = {
  starting: "Starting",
  researcher: "The researcher is checking the evidence",
  analyst: "The analyst is estimating costs and customers",
  reviewer: "The reviewer is challenging the estimates",
  "analyst-revision": "The analyst is revising the estimates",
};
const POLL_MS = 1500;

export default function Home() {
  const [overview, setOverview] = useState<Overview | null>(null);
  const [selected, setSelected] = useState("fitness-app");
  const [adding, setAdding] = useState(false);
  const [job, setJob] = useState<Job | null>(null);
  const [version, setVersion] = useState(0); // reloads the case after a run
  const [error, setError] = useState("");
  const running = job?.state === "running";

  const load = useCallback(
    () => getOverview().then(setOverview, (e: Error) => setError(e.message)),
    [],
  );

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    if (job?.state !== "running") return;
    const timer = setTimeout(async () => {
      try {
        const next = await getJob(job.id);
        if (next.state === "done" && next.case_id) {
          await load();
          setSelected(next.case_id);
          setAdding(false);
          setVersion((v) => v + 1);
        }
        if (next.state === "failed") setError(next.error ?? "The analysis failed.");
        setJob(next);
      } catch (e) {
        setError((e as Error).message);
        setJob(null);
      }
    }, POLL_MS);
    return () => clearTimeout(timer);
  }, [job, load]);

  const start = async (begin: () => Promise<Job>) => {
    setError("");
    try {
      setJob(await begin());
    } catch (e) {
      setError((e as Error).message);
    }
  };

  return (
    <main>
      <header className="top">
        <h1>MarketTwin</h1>
        {overview && (
          <div className="row">
            <label>
              Launch{" "}
              <select
                value={selected}
                onChange={(e) => {
                  setSelected(e.target.value);
                  setAdding(false);
                }}
              >
                {overview.launches.map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.name}
                  </option>
                ))}
              </select>
            </label>
            {!adding && <button onClick={() => setAdding(true)}>Test your own launch</button>}
          </div>
        )}
      </header>

      {running && (
        <p role="status" className="notice">
          {STEPS[job.step] ?? "Working"}… This usually takes one to two minutes.
        </p>
      )}
      {error && (
        <p role="alert" className="notice">
          {error}
        </p>
      )}

      {/* The form stays mounted, so a failed run does not lose what was typed. */}
      {overview && (
        <div hidden={!adding}>
          <LaunchForm
            live={overview.live}
            running={running}
            onCancel={() => setAdding(false)}
            onSubmit={(launch) => start(() => startLaunch(launch))}
          />
        </div>
      )}
      {overview && !adding && (
        <CaseView
          key={`${selected}-${version}`}
          id={selected}
          onRun={overview.live && !running ? () => start(() => startAgain(selected)) : undefined}
        />
      )}
      {!overview && !error && <p role="status">Loading…</p>}
    </main>
  );
}
