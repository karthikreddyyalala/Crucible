import type { PlannedQuestion, QuestionPlan } from "@/types/contracts";
import type { GuestPlan } from "@/types/guest";

/** The next interview's questions with and without memory. Says they changed only when they did. */
export function PlanCompare({ plan, hasWeakSpot }: { plan: GuestPlan; hasWeakSpot: boolean }) {
  if (!plan.changed) {
    return (
      <div>
        <p className="max-w-[65ch] font-sans text-[15px] leading-relaxed text-mist">
          {hasWeakSpot
            ? "Marcus noted a weak spot, but the Planner kept the same questions this time."
            : "Nothing to carry over from this answer, so your next plan stays the same."}
        </p>
        <Questions label="Next interview" plan={plan.after} className="mt-6" />
      </div>
    );
  }
  return (
    <div className="grid gap-10 md:grid-cols-[0.85fr_1.15fr] md:gap-0 md:divide-x md:divide-line">
      <Questions label="Without memory" plan={plan.before} quiet className="md:pr-8" />
      <Questions label="After this answer" plan={plan.after} className="md:pl-8" />
    </div>
  );
}

function Questions({ label, plan, quiet = false, className = "" }: {
  label: string;
  plan: QuestionPlan;
  quiet?: boolean;
  className?: string;
}) {
  return (
    <div className={className}>
      <h3 className={`text-xs ${quiet ? "text-mist" : "text-accent"}`}>{label}</h3>
      <ol aria-label={label} className="mt-2 divide-y divide-line">
        {plan.questions.map((q: PlannedQuestion) => (
          <li key={q.id} className="py-3.5">
            <p className={`font-sans text-[15px] leading-relaxed ${quiet || !q.weightedFromWeakness ? "text-mist" : "text-chalk"}`}>
              {q.prompt}
            </p>
            {q.weightedFromWeakness && <span className="mt-1 block text-xs text-accent">Aimed at a weak spot</span>}
          </li>
        ))}
      </ol>
    </div>
  );
}
