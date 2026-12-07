/** Ten-item SUS survey with explicit consent (U16). */

import { useState, type JSX } from "react";

export const SUS_QUESTIONS: readonly string[] = [
  "I think I would use this system frequently.",
  "I found the system unnecessarily complex.",
  "I thought the system was easy to use.",
  "I think I would need support from a technical person.",
  "I found the functions well integrated.",
  "I thought there was too much inconsistency in the system.",
  "I would imagine most people learn this quickly.",
  "I found the system cumbersome to use.",
  "I felt confident using the system.",
  "I needed to learn many things before using it.",
];

export interface SusSurveyProps {
  onSubmit: (answers: number[], consent: boolean) => Promise<void>;
  surface?: string;
}

export function SusSurvey({ onSubmit, surface = "ops-console" }: SusSurveyProps): JSX.Element {
  const [answers, setAnswers] = useState<(number | null)[]>(Array(10).fill(null));
  const [consent, setConsent] = useState(false);
  const [status, setStatus] = useState("");

  const complete = answers.every((value) => value !== null) && consent;

  return (
    <section aria-label="Usability survey">
      <h2>Usability survey</h2>
      <p>Answer all ten questions and consent before submitting.</p>
      <ol>
        {SUS_QUESTIONS.map((question, index) => (
          <li key={question}>
            <fieldset>
              <legend>{question}</legend>
              {[1, 2, 3, 4, 5].map((value) => (
                <label key={value}>
                  <input
                    type="radio"
                    name={`sus-${index}`}
                    value={value}
                    checked={answers[index] === value}
                    onChange={() => setAnswers((prev) => prev.map((v, i) => i === index ? value : v))}
                  />
                  {value}
                </label>
              ))}
            </fieldset>
          </li>
        ))}
      </ol>
      <label>
        <input
          type="checkbox"
          checked={consent}
          onChange={(event) => setConsent(event.target.checked)}
        />
        I consent to my answers being used for aggregate research.
      </label>
      <button
        type="button"
        disabled={!complete}
        onClick={async () => {
          await onSubmit(answers as number[], consent);
          setStatus("Response recorded");
        }}
      >
        Submit
      </button>
      <p role="status">{status || `Surface: ${surface}`}</p>
    </section>
  );
}
