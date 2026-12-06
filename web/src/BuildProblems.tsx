import type { Value } from "./api";

/** The settings check's problems, as the build recorded them: what is wrong, and the fix. */
export function BuildProblems({ build }: { build: Value }) {
  const problems: Value[] = build.results?.build?.problems || [];
  if (!problems.length) return null;
  return <section className="build-problems" aria-label="Settings problems">
    <h3>Settings problems</h3>
    <ol>
      {problems.map((problem, index) => <li key={index}>
        <span>{problem.message}</span>
        {problem.fix && <p className="hint">Fix: {problem.fix}</p>}
      </li>)}
    </ol>
    <p className="hint">The full list is in worker.log, under Logs.</p>
  </section>;
}
