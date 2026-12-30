import type { GuestPhase } from "@/hooks/useGuestTrial";
import type { TraceStep } from "@/types/guest";

const AGENTS = ["Interviewer", "Evaluator", "Memory", "Planner"];
const RUNNING: Partial<Record<GuestPhase, string>> = { thinking: "Interviewer", judging: "Evaluator", planning: "Planner" };

// "claude-sonnet-4-6" -> "Sonnet 4.6"
const modelName = (id: string) =>
  id.replace(/^claude-([a-z]+)-(\d+)-(\d+).*$/, (_, name: string, major: string, minor: string) =>
    `${name[0].toUpperCase()}${name.slice(1)} ${major}.${minor}`);

/** Which agent ran, on what, how long it took and what it cost. Every figure comes from the server. */
export function TracePanel({ steps, phase }: { steps: TraceStep[]; phase: GuestPhase }) {
  const paid = steps.filter((s) => s.source === "model");
  return (
    <div>
      <ul className="divide-y divide-line border-y border-line">
        {AGENTS.map((agent) => {
          const mine = steps.filter((s) => s.agent === agent);
          const running = RUNNING[phase] === agent;
          return (
            <li key={agent} aria-label={agent} className="py-4">
              <div className="flex items-baseline justify-between gap-3">
                <span className="text-sm text-chalk">{agent}</span>
                {running ? (
                  <span className="flex items-center gap-2 text-xs text-accent">
                    <span className="h-1.5 w-1.5 animate-pulse-dot rounded-full bg-accent" aria-hidden />
                    Working
                  </span>
                ) : (
                  mine.length === 0 && <span className="text-xs text-mist">Waiting</span>
                )}
              </div>
              {mine.map((s, i) => (
                <div key={i} className="mt-2 text-xs leading-relaxed text-mist">
                  <p className="text-chalk">{s.note}</p>
                  {s.source === "model" ? (
                    <p className="mt-0.5 flex flex-wrap justify-between gap-x-3">
                      <span>{modelName(s.model)}</span>
                      <span>{`${s.latencyS.toFixed(1)} s, $${s.costUsd.toFixed(3)}`}</span>
                    </p>
                  ) : (
                    <p className="mt-0.5">Computed in code</p>
                  )}
                </div>
              ))}
            </li>
          );
        })}
      </ul>
      {paid.length > 0 && (
        <p className="mt-3 flex justify-between gap-3 text-xs text-mist">
          <span>{phase === "done" ? "Whole trial" : "So far"}</span>
          <span className="text-chalk">
            {`${paid.reduce((t, s) => t + s.latencyS, 0).toFixed(1)} s, $${paid.reduce((t, s) => t + s.costUsd, 0).toFixed(3)}`}
          </span>
        </p>
      )}
    </div>
  );
}
