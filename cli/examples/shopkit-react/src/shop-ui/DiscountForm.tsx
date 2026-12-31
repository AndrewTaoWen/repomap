import { useState } from "react";

/** A text box for a discount code and an Apply button. Says when a code isn't one. */
export function DiscountForm({ onApply }: { onApply: (code: string) => boolean }) {
  const [code, setCode] = useState("");
  const [problem, setProblem] = useState("");

  function apply() {
    setProblem(onApply(code) ? "" : `${code} isn't a discount code`);
  }

  return (
    <div>
      <label>
        Discount code
        <input value={code} onChange={event => setCode(event.target.value)} />
      </label>
      <button onClick={apply}>Apply</button>
      {problem && <p role="alert">{problem}</p>}
    </div>
  );
}
