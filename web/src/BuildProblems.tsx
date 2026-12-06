import type { Value } from "./api";

/** The settings check's problems, as the build recorded them: what is wrong, and the fix. */
export function BuildProblems({ build }: { build: Value }) {
  const problems: Value[] = build.results?.build?.problems || [];
  if (!problems.length) return null;
  const count: number = build.results.build.problem_count || problems.length;
  return <section className="build-problems" aria-label="Settings problems">
    <h3>Settings problems</h3>
    <p>The settings check found {count === 1 ? "a problem" : `${count} problems`}, so the book was not compiled.</p>
    <ol>
      {problems.map((problem, index) => <li key={index}>
        <span>{problem.message}</span>
        {problem.fix && <p className="hint">Fix: {problem.fix}</p>}
      </li>)}
    </ol>
    <p className="hint">
      {count > problems.length ? `The first ${problems.length} are shown. ` : ""}
      The full list is in worker.log, under Logs.
    </p>
  </section>;
}
